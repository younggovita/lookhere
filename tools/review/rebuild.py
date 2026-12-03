"""Rebuild a COPY of a recording with the current worker and print the paste summary.

    venv\\Scripts\\python.exe -I tools\\review\\rebuild.py <recording> <scratch_dir> [variant ...] [--video]
    venv/bin/python -I tools/review/rebuild.py <recording> <scratch_dir> ...   (Mac)

The source folder is only read. The copy goes to <scratch_dir>\\<variant-name> (replaced if there).
Variants (edge cases), combinable:
  nomic      delete audio.wav (no voice)
  noclicks   empty the click list
  novideo    drop the screen videos and events.json "video"
  onemon     keep only the primary monitor's frames and the cursor on it
  trim       edits.json trim of 20 s .. duration-20 s
  pauses     pretend 30-40 s and 90-95 s were paused
  dropraw    delete frames_raw (as --drop-raw does)
By default the worker runs with --no-video (fast); --video builds preview.mp4 too.
--app=<dir> runs process.py from an old_app.py copy (older revision) instead of the live code.
--exe=<Lookhere.exe> runs an installed copy's worker instead (call rebuild.py from a .ps1: a hook blocks
  built exes from Git Bash). result.json "model" shows the installed build's speech model and device.
Prints: exit code, PASTE seconds, every note line of message.txt, the attached files, result.json timings.
"""
import json
import os
import shutil
import subprocess
import sys
import time

# -I ignores PYTHONIOENCODING: without this a non-English folder name crashes the PRINT (cp1252), not the app.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUTPUTS = {"notes.txt", "message.txt", "paste.json", "result.json", "review.md", "recording.md",
           "transcript.txt", "preview.mp4", "preview.jpg", "preview.new.mp4", "frames"}


def copy(src, dst):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(dst)
    for n in os.listdir(src):
        if n in OUTPUTS:
            continue
        p = os.path.join(src, n)
        (shutil.copytree if os.path.isdir(p) else shutil.copy2)(p, os.path.join(dst, n))


def apply(dst, variants):
    ev = os.path.join(dst, "events.json")
    with open(ev, encoding="utf-8") as f:
        m = json.load(f)
    if "nomic" in variants and os.path.exists(os.path.join(dst, "audio.wav")):
        os.remove(os.path.join(dst, "audio.wav"))
    if "noclicks" in variants:
        m["clicks"] = []
        m["frames"] = [f for f in m["frames"] if f.get("kind") not in ("click", "after_click")]
    if "novideo" in variants:
        m.pop("video", None)
        for n in os.listdir(dst):
            if n.endswith((".mkv", ".mp4")):
                os.remove(os.path.join(dst, n))
    if "onemon" in variants:
        prim = next((i for i, mo in enumerate(m["monitors"]) if mo.get("is_primary")), 1)
        mo = m["monitors"][prim]
        inside = lambda x, y: mo["left"] <= x < mo["left"] + mo["width"] and mo["top"] <= y < mo["top"] + mo["height"]
        m["frames"] = [dict(f, monitor=1) for f in m["frames"] if f["monitor"] == prim]
        m["clicks"] = [c for c in m["clicks"] if inside(c["x"], c["y"])]
        m["track"] = [p for p in m.get("track", []) if inside(p[1], p[2])]
        m["monitors"] = [dict(mo), dict(mo)]
    if "pauses" in variants:
        m["pauses"] = [[30.0, 40.0], [90.0, 95.0]]
    if "trim" in variants:
        d = float(m["duration"])
        with open(os.path.join(dst, "edits.json"), "w", encoding="utf-8") as f:
            json.dump({"trim": [20.0, d - 20.0]}, f)
    if "dropraw" in variants:
        shutil.rmtree(os.path.join(dst, "frames_raw"), ignore_errors=True)
    with open(ev, "w", encoding="utf-8") as f:
        json.dump(m, f)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    video = "--video" in sys.argv
    src, scratch, variants = os.path.abspath(args[0]), os.path.abspath(args[1]), set(args[2:])
    if os.path.commonpath([src, scratch]) == src:
        sys.exit("scratch_dir must not be inside the recording")
    dst = os.path.join(scratch, "-".join(sorted(variants)) or "plain")
    copy(src, dst)
    apply(dst, variants)
    code = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--app=")), APP)  # old_app.py copy
    py = os.path.join(APP, "venv", "Scripts", "python.exe") if os.name == "nt" else os.path.join(APP, "venv", "bin", "python")
    cmd = [py, "-I", os.path.join(code, "process.py"), dst]
    if not os.path.exists(py):  # a git worktree has no venv of its own: use the one running this script
        py = sys.executable
    cmd = [py, "-I", os.path.join(code, "process.py"), dst]
    exe = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--exe=")), None)
    if exe:  # an INSTALLED copy's worker (Lookhere.exe --worker), e.g. to check its speech model/device
        cmd = [exe, "--worker", dst]
    if not video:
        cmd.append("--no-video")
    T = time.monotonic()
    p = subprocess.run(cmd, cwd=APP, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    print("folder:", dst)
    print("exit:", p.returncode, " wall %.1fs" % (time.monotonic() - T))
    print("\n".join(l for l in p.stdout.splitlines() if not l.startswith("STAGE")))
    if p.returncode:
        print("STDERR tail:\n" + p.stderr[-2000:])
        return
    try:
        print(open(os.path.join(dst, "message.txt"), encoding="utf-8").read())
        print(json.dumps(json.load(open(os.path.join(dst, "paste.json"), encoding="utf-8"))["files"]))
        r = json.load(open(os.path.join(dst, "result.json"), encoding="utf-8"))
        print("result:", {k: r.get(k) for k in ("duration", "kept", "trim", "video", "images", "model", "seconds")})
    except Exception as e:
        print("missing output: %r" % e)


if __name__ == "__main__":
    main()
