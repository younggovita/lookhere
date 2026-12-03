"""NVIDIA cuBLAS libraries for GPU speech, fetched once on demand instead of shipped in the installer.

The installer leaves out the CUDA libraries (~770 MB). On a PC with an NVIDIA GPU, ensure() downloads
the nvidia-cublas-cu12 wheel from PyPI, checks its SHA-256 against the digest PyPI publishes, and
extracts just the two DLLs CTranslate2 loads for large-v3-turbo into <DATA>\\gpu\\nvidia\\cublas\\bin.
paths.CUDA_DIRS picks that folder up on the next start, so process.py then uses the GPU.
Nothing here runs on a Mac.
"""
import hashlib
import json
import os
import time
import urllib.request
import zipfile

import paths

# Keep in step with the nvidia-cublas-cu12 pin in requirements (build.py checks this).
CUBLAS_VERSION = "12.9.2.10"
PYPI_JSON = "https://pypi.org/pypi/nvidia-cublas-cu12/%s/json" % CUBLAS_VERSION
WHEEL_PLATFORM = "win_amd64"
DLLS = ("cublas64_12.dll", "cublasLt64_12.dll")
WHEEL_PREFIX = "nvidia/cublas/bin/"  # where the DLLs sit inside the wheel

GPU_DIR = os.path.join(paths.DATA, "gpu")
LIB_DIR = os.path.join(GPU_DIR, "nvidia", "cublas", "bin")
MANIFEST = "manifest.json"
LOCK_STALE_SECONDS = 3 * 3600
NEEDED_BYTES = 1500 * 1024 * 1024  # wheel (~0.5 GB) plus the extracted DLLs (~0.8 GB)


def has_nvidia():
    """True on Windows when an NVIDIA driver is installed (nvcuda.dll ships with it)."""
    if paths.MAC or os.name != "nt":
        return False
    return os.path.exists(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvcuda.dll"))


def _ssl_context():
    """Same as updater._ssl_context: the Mac app has no CA roots of its own. (This module is Windows-only
    in practice, so it only matters if someone calls it elsewhere.)"""
    if not paths.MAC:
        return None
    import ssl
    import truststore
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _get(url, accept="*/*"):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "Lookhere/" + paths.VERSION})
    return urllib.request.urlopen(req, timeout=30, context=_ssl_context())


def installed():
    """Both DLLs are in LIB_DIR with the sizes recorded when they were installed."""
    try:
        with open(os.path.join(LIB_DIR, MANIFEST), encoding="utf-8") as f:
            sizes = json.load(f)["files"]
        return all(os.path.getsize(os.path.join(LIB_DIR, n)) == sizes.get(n, -1) for n in DLLS)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _wheel_info():
    """(url, sha256, size) of the win_amd64 wheel, from PyPI's JSON API."""
    with _get(PYPI_JSON, accept="application/json") as r:
        meta = json.load(r)
    for f in meta.get("urls", []):
        if f.get("packagetype") == "bdist_wheel" and f["filename"].endswith(WHEEL_PLATFORM + ".whl"):
            return f["url"], f["digests"]["sha256"].lower(), int(f.get("size") or 0)
    raise ValueError("PyPI has no %s wheel for nvidia-cublas-cu12 %s" % (WHEEL_PLATFORM, CUBLAS_VERSION))


def _download(url, sha256, dest, progress):
    h = hashlib.sha256()
    with _get(url, accept="application/octet-stream") as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if total:
                progress(0.9 * done / total)
    if total and done != total:
        raise ValueError("the download was cut short")
    if h.hexdigest().lower() != sha256:
        raise ValueError("the downloaded file doesn't match its published SHA-256")


def _extract(wheel, progress):
    """Pull the two DLLs out of the wheel into LIB_DIR; each lands under its real name only when complete."""
    os.makedirs(LIB_DIR, exist_ok=True)
    sizes = {}
    with zipfile.ZipFile(wheel) as z:
        for i, name in enumerate(DLLS):
            info = z.getinfo(WHEEL_PREFIX + name)
            part = os.path.join(LIB_DIR, name + ".part")
            n = 0
            with z.open(info) as src, open(part, "wb") as dst:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    dst.write(chunk)
                    n += len(chunk)
            if n != info.file_size:
                raise ValueError("%s came out the wrong size" % name)
            sizes[name] = n
            progress(0.9 + 0.1 * (i + 1) / (len(DLLS) + 1))
    for name in DLLS:
        os.replace(os.path.join(LIB_DIR, name + ".part"), os.path.join(LIB_DIR, name))
    return sizes


def _cleanup():
    """Remove partial files left by a failed or killed attempt (only called while holding the lock)."""
    for folder in (GPU_DIR, LIB_DIR):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            if n.endswith(".part") or (n.startswith("cublas-") and n.endswith(".whl")):
                try:
                    os.remove(os.path.join(folder, n))
                except OSError:
                    pass


def _lock():
    """Create the lock file, or return None if another copy holds it (a lock over 3 hours old is stale)."""
    path = os.path.join(GPU_DIR, "install.lock")
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return path
        except FileExistsError:
            try:
                with open(path, encoding="ascii", errors="replace") as fh:
                    owner = fh.read().strip()
                # stale: over 3 hours old, or its Lookhere has quit (closed, or replaced by an update)
                age = time.time() - os.path.getmtime(path)
                # stale too: empty for over a minute (it quit between creating the lock and writing its id)
                if age > LOCK_STALE_SECONDS or not _alive(owner) or (not owner and age > 60):
                    os.remove(path)
                    continue
            except OSError:
                pass
            return None
    return None


def _alive(pid):
    """True if a process with this id is running (unknown or unreadable counts as running)."""
    try:
        pid = int(pid)
    except ValueError:
        return True
    if pid == os.getpid():
        return True
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return k32.GetLastError() == 5  # access denied: it exists
    try:
        code = ctypes.c_ulong()
        return not k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def ensure(progress=lambda frac: None, log=print):
    """Make sure the cuBLAS DLLs are in LIB_DIR. True if they are (already there or just installed);
    False, with the reason logged, if this PC has no NVIDIA GPU, another copy is installing, or the
    download failed. A failure leaves nothing partial behind and never raises."""
    if installed():
        return True
    if not has_nvidia():
        log("GPU speech: no NVIDIA GPU found, using the CPU")
        return False
    try:
        os.makedirs(GPU_DIR, exist_ok=True)
        lock = _lock()
    except OSError as e:
        log("GPU speech: can't write to %s (%s)" % (GPU_DIR, e))
        return False
    if lock is None:
        log("GPU speech: another Lookhere is already downloading the GPU libraries")
        return False
    wheel = None
    try:
        if installed():  # another copy finished while we were checking
            return True
        _cleanup()
        free = __import__("shutil").disk_usage(GPU_DIR).free
        if free < NEEDED_BYTES:
            raise OSError("needs about %d MB free, only %d MB left" % (NEEDED_BYTES >> 20, free >> 20))
        log("GPU speech: downloading NVIDIA cuBLAS %s (one time, about 500 MB)" % CUBLAS_VERSION)
        url, sha256, _size = _wheel_info()
        wheel = os.path.join(GPU_DIR, "cublas-%d.whl" % os.getpid())
        _download(url, sha256, wheel, progress)
        sizes = _extract(wheel, progress)
        os.remove(wheel)
        wheel = None
        tmp = os.path.join(LIB_DIR, MANIFEST + ".part")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"package": "nvidia-cublas-cu12", "version": CUBLAS_VERSION, "wheel_sha256": sha256,
                       "files": sizes}, f, indent=1)
        os.replace(tmp, os.path.join(LIB_DIR, MANIFEST))
        progress(1.0)
        log("GPU speech: cuBLAS installed")
        return True
    except Exception as e:
        log("GPU speech: couldn't get the NVIDIA libraries (%s: %s), using the CPU" % (type(e).__name__, e))
        for name in DLLS + (MANIFEST,):  # a half-installed set is worse than none
            if not installed():
                try:
                    os.remove(os.path.join(LIB_DIR, name))
                except OSError:
                    pass
        return False
    finally:
        if wheel:
            try:
                os.remove(wheel)
            except OSError:
                pass
        _cleanup()
        try:
            os.remove(lock)
        except OSError:
            pass
