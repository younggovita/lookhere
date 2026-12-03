"""Turn a raw Lookhere recording folder into what gets pasted into an AI chat.

Usage: process.py <recording_dir> [--wait] [--frame M:SS] [--no-video]

In this order (the paste never waits for the video):
  transcript.txt  timed transcript (large-v3-turbo on the GPU when there is one, else small.en)
  frames/, review.md, message.txt, paste.json
                  the notes and their frames (notes.py); "PASTE" on stdout tells the app to paste
  preview.mp4     the screen video following the cursor across monitors, with the voice, for
                  replaying from History (chats don't watch video)
  result.json     lengths, counts and timings
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import queue
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with -I: find paths.py
import paths  # noqa: E402

# CUDA libraries: the nvidia-* wheels in the source venv, or the two DLLs installed copies fetch (gpu_libs.py).
for _b in paths.CUDA_DIRS:
    os.add_dll_directory(_b)
    os.environ["PATH"] = _b + os.pathsep + os.environ["PATH"]

MAX_FRAMES = 36
LONG_EDGE = 1568       # Claude's sweet spot for image detail vs tokens
TRAIL_SECONDS = 2.0


def fmt(t):
    t = int(round(t))
    return "%d:%02d" % (t // 60, t % 60)


AUDIO_BLOCK = 1 << 20  # frames read at a time when preparing the voice track


def mono_audio(rec_dir):
    """Pick the loudest channel (audio interfaces often put the mic on input 1 only)."""
    src = os.path.join(rec_dir, "audio.wav")
    if not os.path.exists(src):
        return None
    # Read in blocks: a long recording (48 kHz stereo is ~690 MB an hour as float32) must not need
    # several copies of itself in memory at once to be built.
    with sf.SoundFile(src) as f:
        total, sr = f.frames, f.samplerate
        if total == 0:
            return None
        energy = np.zeros(f.channels, np.float64)
        for block in f.blocks(blocksize=AUDIO_BLOCK, dtype="float32", always_2d=True):
            energy += np.square(block, dtype=np.float64).sum(axis=0)
        ch = int(np.argmax(energy))
        # Whisper wants 16 kHz mono float32; passing an array skips PyAV decoding.
        n = int(total * 16000 / sr)
        out = np.empty(n, np.float32)
        step = (total - 1) / (n - 1) if n > 1 else 0.0  # the sample positions np.linspace(0, total - 1, n) gives
        per_block = max(1, int(AUDIO_BLOCK * 16000 / sr))
        for j0 in range(0, n, per_block):
            j1 = min(n, j0 + per_block)
            pos = np.arange(j0, j1, dtype=np.float64) * step
            if j1 == n and n > 1:
                pos[-1] = total - 1
            a = int(pos[0])
            b = min(total, int(pos[-1]) + 2)  # one sample past the last position: the interpolation reads it
            f.seek(a)
            x = f.read(b - a, dtype="float32", always_2d=True)[:, ch]
            out[j0:j1] = np.interp(pos - a, np.arange(len(x)), x)
        return out


def _metal():
    try:
        import speech_mlx
        return speech_mlx.available()
    except Exception:
        return False


# The large model on the GPU (NVIDIA with its libraries here, or an Apple Silicon Mac), raced
# against the small one on the CPU.
MODELS = ([("large-v3-turbo", "cuda", "float16")] if paths.GPU_SPEECH else
          [("large-v3-turbo", "metal", "float16")] if paths.MAC and _metal() else []) + [("small.en", "cpu", "int8")]


def whisper_model(name, device, compute, download=True, **kw):
    """The speech model from this computer's copy, with no network call; downloaded only if it
    isn't here yet (first run) and `download` allows it."""
    if device == "metal":
        import speech_mlx
        return speech_mlx.MetalWhisper(download=download)
    from faster_whisper import WhisperModel
    try:
        return WhisperModel(name, device=device, compute_type=compute, local_files_only=True, **kw)
    except Exception:
        if not download:
            raise
        return WhisperModel(name, device=device, compute_type=compute, **kw)


def load_model(start=0):
    last = None
    for i, (name, device, compute) in enumerate(MODELS[start:], start=start):
        try:
            return whisper_model(name, device, compute), i
        except Exception as e:
            last = e
            print("loading %s on %s failed: %r" % (name, device, e), file=sys.stderr)
    raise last


def load_models(download=False):
    """Every model in MODELS that loads: the GPU one and a small CPU one. Only the small one is
    fetched here on a first run; the GPU one (~1.6 GB) is fetched in the background by --download,
    so a recording never waits on it."""
    loaded = []
    for i, (name, device, compute) in enumerate(MODELS):
        try:
            kw = {"cpu_threads": 4} if device == "cpu" else {}
            loaded.append((whisper_model(name, device, compute, download=download or device == "cpu", **kw), i))
            if download:
                print("LOADED %s on %s" % (name, device), flush=True)
        except Exception as e:
            print("loading %s on %s failed: %r" % (name, device, e), file=sys.stderr)
    return loaded


# Names and UI words the speech model should expect, given to it as "hotwords" in every 30 s window.
# Hotwords help the model spell names it would otherwise mishear (from Mahon's v2). Add your own with "vocabulary"
# in config.json (a list of words or one string).
VOCAB = "Lookhere, Claude, ChatGPT, Codex. The nav, hero, CTA button, dropdown, modal, tooltip, hover state, padding."


def vocabulary(cfg):
    extra = cfg.get("vocabulary") or ""
    if isinstance(extra, (list, tuple)):
        extra = ", ".join(str(w) for w in extra if str(w).strip())
    extra = str(extra).strip().rstrip(".")
    return (extra + ". " + VOCAB) if extra else VOCAB


class Cancelled(Exception):
    """The other speech model already won the race; stop after the current piece."""


def transcribe_race(audio, models, vocab=VOCAB):
    """Run every loaded model at once and take the first to finish. Normally the GPU wins in a
    couple of seconds; when another app (Blender, a game) has the GPU pinned, GPU transcription
    can take 50x longer and the CPU model wins instead. The loser stops after its current piece."""
    if not models:
        return transcribe(audio, vocab=vocab)
    results = queue.Queue()
    cancel = threading.Event()

    def run(model, idx):
        try:
            results.put(("ok", transcribe(audio, model, idx, fallback=False, vocab=vocab, cancel=cancel)))
        except Exception as e:
            results.put(("err", e))

    for model, idx in models:
        threading.Thread(target=run, args=(model, idx), daemon=True).start()
    try:
        return _first_result(results, models)
    finally:
        cancel.set()


def _first_result(results, models):
    # On a Mac (M1, 8 GB) the large model takes 1.5-2.5x as long as small.en even with the GPU free
    # (1:07 of speech: 9.5-10.6 s vs 6.1-6.6 s side by side), so a plain race never used it. Wait for
    # it until 3x the CPU model's time; past that the GPU is busy elsewhere, so take small.en.
    metal = any(MODELS[idx][1] == "metal" for _, idx in models)
    t0, err, early = time.monotonic(), None, None
    for left in range(len(models), 0, -1):
        try:
            kind, val = results.get(timeout=None if early is None else
                                    max(0.0, 3 * early[1] - (time.monotonic() - t0)))
        except queue.Empty:
            return early[0]
        if kind != "ok":
            err = val
            if early is not None and left == 1:
                return early[0]
            continue
        if not metal or val[1].endswith("Mac's GPU") or left == 1:
            return val
        early = (val, time.monotonic() - t0)
    if early is not None:
        return early[0]
    raise err


# ---------- long recordings: transcribe in pieces ----------
# The speech model builds its features for everything it is given at once (~50 MB per minute of
# speech on large-v3-turbo: ~9 GB for 3 h of talking). So a long recording goes through it in pieces
# of about CHUNK_SECONDS, cut where the voice track is quiet. The model already reads 30 s windows
# independently (condition_on_previous_text=False), so a cut in a pause changes nothing it could
# have used. Only if there is no pause to cut in (a continuous run of speech or noise) does a cut
# fall mid-sound: those two pieces overlap by 2*CHUNK_OVERLAP seconds and the seam is put in a gap
# that both transcripts agree is empty, so no word is cut in two. Where the two transcripts disagree
# about the overlap itself (the model heard it differently each time) a filler or a word can still be
# lost or doubled there: measured at about one word per seam on forced seams in real speech.
SR = 16000
CHUNK_SECONDS = 300.0   # target length of one piece (~250 MB of speech features on the large model)
CHUNK_SLACK = 60.0      # a pause may be this much earlier or later than the target
CHUNK_OVERLAP = 5.0     # seconds on each side of a cut that had no pause to land in
MIN_PAUSE = 0.2         # shortest quiet stretch worth cutting in (seconds)


def _quiet_run(audio, a, b):
    """The longest quiet stretch inside audio[a:b] (sample numbers): (length_seconds, middle_sample),
    or (0, None). Quiet = 20 ms frames under 1.5x the window's 20th-percentile level (its own room
    noise or softest speech, so it adapts to a noisy room) and never above a quarter of its 90th
    percentile (so a window of unbroken speech has no "quiet" in it)."""
    frame = SR // 50
    n = (b - a) // frame
    if n < 2:
        return 0.0, None
    x = np.asarray(audio[a:a + n * frame], np.float32).reshape(n, frame)
    rms = np.sqrt(np.mean(np.square(x, dtype=np.float32), axis=1, dtype=np.float32))
    p20, p90 = np.percentile(rms, (20, 90))
    quiet = rms < max(min(float(p20) * 1.5, float(p90) * 0.25), 1e-4)
    edges = np.flatnonzero(np.diff(np.concatenate(([0], quiet.view(np.int8), [0]))))
    if not len(edges):
        return 0.0, None
    starts, ends = edges[0::2], edges[1::2]
    k = int(np.argmax(ends - starts))
    return (ends[k] - starts[k]) * frame / SR, a + int((starts[k] + ends[k]) // 2) * frame


def chunk_plan(audio, target=None):
    """Where to cut a long voice track: a list of pieces {"a": first sample, "b": end sample,
    "cut": sample of the cut before this piece or None, "overlap": True if that cut had no pause to
    land in}. A track under 1.5x the target is one piece, exactly as before pieces existed."""
    target = float(CHUNK_SECONDS if target is None else target)
    n = len(audio)
    if target <= 0 or n <= 1.5 * target * SR:
        return [{"a": 0, "b": n, "cut": None, "overlap": False}]
    slack = min(CHUNK_SLACK, target / 3)
    ov = int(CHUNK_OVERLAP * SR)
    pieces, a, cut, over = [], 0, None, False  # a: where the next piece's audio starts
    pos = 0                                    # where the next piece's own part starts
    while True:
        if n - pos <= 1.5 * target * SR:
            pieces.append({"a": a, "b": n, "cut": cut, "overlap": over})
            return pieces
        want = pos + int(target * SR)
        length, mid = _quiet_run(audio, want - int(slack * SR), want + int(slack * SR))
        if length >= MIN_PAUSE:
            nxt, nover = mid, False
        else:
            nxt, nover = want, True
        pieces.append({"a": a, "b": min(n, nxt + (ov if nover else 0)), "cut": cut, "overlap": over})
        a, pos, cut, over = nxt - (ov if nover else 0), nxt, nxt, nover


def _seam(prev, new, cut):
    """Where to join two overlapping transcripts (times in seconds): the middle of the longest
    stretch around `cut` that is free of words in both."""
    lo, hi = cut - CHUNK_OVERLAP, cut + CHUNK_OVERLAP
    spans = sorted((w["start"], w["end"]) for ws in (prev, new) for w in ws if w["end"] > lo and w["start"] < hi)
    best, edge = (0.0, cut), lo
    for s, e in spans + [(hi, hi)]:
        if s - edge > best[0]:
            best = (s - edge, (s + edge) / 2)
        edge = max(edge, e)
    return best[1]


def _join(prev, new, cut_s):
    seam = _seam(prev, new, cut_s)
    keep = [w for w in prev if (w["start"] + w["end"]) / 2 < seam]
    return keep + [w for w in new if (w["start"] + w["end"]) / 2 >= seam]


def transcribe_pieces(audio, run, cancel=None, plan=None):
    """Run `run(piece_audio) -> words (seconds from the piece's start)` over each piece of a long
    track and join the results into one word list in the track's own timeline."""
    words = []
    for p in plan or chunk_plan(audio):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        t0 = p["a"] / SR
        got = [dict(w, start=w["start"] + t0, end=w["end"] + t0) for w in run(audio[p["a"]:p["b"]])]
        words = _join(words, got, p["cut"] / SR) if p["overlap"] else words + got
    return words


def transcribe(audio, model=None, idx=0, fallback=True, vocab=VOCAB, cancel=None):
    """Word-timed transcript. Falls back to the next model in MODELS if one fails."""
    while True:
        if model is None:
            model, idx = load_model(idx)
        try:
            if MODELS[idx][1] == "metal":
                return transcribe_pieces(audio, lambda a: model.words(a, vocab), cancel), "large-v3-turbo on the Mac's GPU"

            def run(a):
                segs, _ = model.transcribe(a, language="en", vad_filter=True, word_timestamps=True,
                                           condition_on_previous_text=False, hotwords=vocab or None)
                return [{"start": w.start, "end": w.end, "word": w.word.strip()}
                        for s in segs for w in (s.words or []) if w.word.strip()]
            return transcribe_pieces(audio, run, cancel), "%s on %s" % MODELS[idx][:2]
        except Cancelled:
            raise
        except Exception as e:
            print("transcribe with %s failed: %r" % (MODELS[idx][0], e), file=sys.stderr)
            if not fallback or idx + 1 >= len(MODELS):
                raise
            model, idx = None, idx + 1


def phrases(words, max_words=14, gap=0.5):
    """Group words into short phrases: break on sentence/comma punctuation, pauses, or length."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if (nxt is None or w["word"][-1:] in ".?!," or nxt["start"] - w["end"] > gap
                or len(cur) >= max_words):
            out.append({"start": cur[0]["start"], "end": cur[-1]["end"],
                        "text": " ".join(x["word"] for x in cur)})
            cur = []
    return out


def annotate(raw_path, frame, out_path, trail=(), long_edge=None):
    img = Image.open(raw_path).convert("RGB")
    d = ImageDraw.Draw(img)
    x, y = frame["cursor"]
    s = max(1.0, img.width / 1600)
    if len(trail) >= 2:
        # Where the cursor travelled in the seconds before this frame (faint to strong).
        n = len(trail)
        for i in range(1, n):
            a = int(60 + 160 * i / n)
            d.line((*trail[i - 1], *trail[i]), fill=(255, 170 - a // 4, 0), width=int(3 * s))
    if frame["kind"] == "click":
        for r, w in ((34, 6), (22, 3)):
            r *= s
            d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 0, 0), width=int(w * s))
        d.line((x - 46 * s, y, x - 12 * s, y), fill=(255, 0, 0), width=int(3 * s))
        d.line((x + 12 * s, y, x + 46 * s, y), fill=(255, 0, 0), width=int(3 * s))
    else:
        r = 16 * s
        d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 200, 0), width=int(4 * s))
    edge = long_edge or LONG_EDGE
    if max(img.size) > edge:
        k = edge / max(img.size)
        img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    img.save(out_path, quality=82)


ffmpeg_exe = paths.ffmpeg_exe


def build_preview_video(rec, meta, audio, out_path, size=(1280, 720)):
    """Slideshow of every captured frame, timed as recorded, with the voice. Returns True on success."""
    exe = ffmpeg_exe()
    frames = meta["frames"]
    if not exe or not frames:
        return False
    track = meta.get("track", [])
    with tempfile.TemporaryDirectory() as tmp:
        lines = []
        for i, f in enumerate(frames):
            marked = os.path.join(tmp, "m%05d.jpg" % i)
            annotate(os.path.join(rec, "frames_raw", f["file"]), f, marked,
                     trail_for(f, track, meta["monitors"]), long_edge=max(size))
            # Letterbox onto one canvas size so frames from different monitors can be joined.
            im = Image.open(marked)
            canvas = Image.new("RGB", size)
            im.thumbnail(size)
            canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
            canvas.save(marked, quality=85)
            start = 0.0 if i == 0 else f["t"]
            end = frames[i + 1]["t"] if i + 1 < len(frames) else meta["duration"]
            lines.append("file '%s'\nduration %.3f" % (concat_path(marked), max(0.05, end - start)))
        lines.append("file '%s'" % concat_path(os.path.join(tmp, "m%05d.jpg" % (len(frames) - 1))))
        listing = os.path.join(tmp, "list.txt")
        with open(listing, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        cmd = [exe, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing]
        if audio is not None:
            voice = os.path.join(tmp, "voice.wav")
            sf.write(voice, audio, 16000, subtype="PCM_16")
            cmd += ["-i", voice, "-c:a", "aac", "-b:a", "64k"]
        cmd += ["-r", "10", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", "-t", "%.2f" % meta["duration"], out_path]
        ok, err = run_ffmpeg(cmd)
        if not ok:
            print("preview video failed: %s" % err[-1000:], file=sys.stderr)
            return False
    return True


def concat_path(path):
    """A path for ffmpeg's concat list: forward slashes, and an apostrophe (a user called O'Brien) escaped."""
    return path.replace("\\", "/").replace("'", "'\\''")


FFMPEG_TIMEOUT = 900  # seconds; main() raises it for long recordings


def run_ffmpeg(cmd, timeout=None):
    """Run ffmpeg to the end; (ok, stderr). A hung ffmpeg is killed rather than left to block the build."""
    timeout = timeout or FFMPEG_TIMEOUT
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=paths.NO_WINDOW, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "timed out after %ds" % timeout
    except OSError as e:
        return False, repr(e)
    return r.returncode == 0, r.stderr or ""


def video_frame(exe, path, t, size=(96, 54)):
    """Grey thumbnail of one video frame at t seconds, for matching outputs to monitors."""
    r = subprocess.run([exe, "-v", "error", "-ss", "%.2f" % max(0.0, t), "-i", path, "-frames:v", "1",
                        "-vf", "scale=%d:%d,format=gray" % size, "-f", "rawvideo", "-"],
                       capture_output=True, creationflags=paths.NO_WINDOW)
    if len(r.stdout) != size[0] * size[1]:
        return None
    return np.frombuffer(r.stdout, np.uint8).reshape(size[1], size[0]).astype(np.float32)


def file_offsets(v):
    """Seconds after the recording's start that frame 0 of each screen video was captured (each
    monitor has its own recorder since 0.4; older recordings have one offset for all)."""
    offs = v.get("offsets") or []
    return [offs[i] if i < len(offs) and offs[i] is not None else v["offset"] for i in range(len(v["files"]))]


def map_outputs(exe, rec, meta):
    """Which video file shows which monitor: compare a captured frame of each monitor with each video."""
    v = meta["video"]
    n_mon = len(meta["monitors"]) - 1
    mapping, used = {}, set()
    for mon in range(1, n_mon + 1):
        f = next((f for f in meta["frames"] if f["monitor"] == mon), None)
        if f is None:
            continue
        ref = np.asarray(Image.open(os.path.join(rec, "frames_raw", f["file"])).convert("L").resize((96, 54)),
                         np.float32)
        offs = file_offsets(v)
        with ThreadPoolExecutor(len(v["files"])) as ex:
            ths = list(ex.map(lambda i: video_frame(exe, os.path.join(rec, v["files"][i]),
                                                    max(f["t"], offs[i] + 0.1) - offs[i]), range(len(v["files"]))))
        scores = [999.0 if th is None else float(np.abs(th - ref).mean()) for th in ths]
        best = int(np.argmin(scores))
        if best not in used:
            mapping[mon], _ = best, used.add(best)
    rest = [i for i in range(len(v["files"])) if i not in used]
    for mon in range(1, n_mon + 1):
        if mon not in mapping and rest:
            mapping[mon] = rest.pop(0)
    return mapping


def monitor_segments(meta, start, end, hold=0.7):
    """[(t0, t1, monitor)] following the cursor, switching only once it stays on a monitor for `hold` s."""
    mons = meta["monitors"]

    def mon_at(x, y):
        for i, m in enumerate(mons[1:], start=1):
            if m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]:
                return i
        return 1

    track = [(t, mon_at(x, y)) for t, x, y in meta.get("track", [])]
    first = meta["frames"][0]["monitor"] if meta["frames"] else 1
    if not track:
        return [(start, end, first)]
    segs, cur, seg_start, cand, cand_t = [], track[0][1], start, None, None
    for t, m in track:
        if m == cur:
            cand = None
        elif cand != m:
            cand, cand_t = m, t
        elif t - cand_t >= hold:
            if cand_t > seg_start:
                segs.append((seg_start, cand_t, cur))
            cur, seg_start, cand = m, cand_t, None
    segs.append((seg_start, end, cur))
    return [(max(a, start), min(b, end), m) for a, b, m in segs if min(b, end) - max(a, start) > 0.05]


# GPU decode and encode for the preview: NVIDIA on Windows, the Apple media engine on a Mac.
HWACCEL = "videotoolbox" if paths.MAC else "cuda"
HW_CODEC = (["-c:v", "h264_videotoolbox", "-q:v", "60"] if paths.MAC
            else ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "26"])


def build_full_preview(rec, meta, audio, out_path, size=(1920, 1080), kept=None):
    """Real screen video with the cursor, following whichever monitor the cursor is on, plus the voice."""
    exe = ffmpeg_exe()
    v = meta.get("video")
    if not exe or not v or not all(os.path.exists(os.path.join(rec, f)) for f in v["files"]):
        return False
    mapping = map_outputs(exe, rec, meta)
    # Recording (voice, clicks) starts the instant the hotkey is pressed; the screen video joins
    # ~1-2s later. The preview covers the whole recording: the first video frame is held until then.
    lead = max(0.0, v["offset"])
    segs = monitor_segments(meta, lead, meta["duration"])
    kept = kept or [(0.0, meta["duration"])]
    # keep only the parts of each monitor segment that survive pauses and trims
    segs = [(max(a, x), min(b, y), mon) for a, b, mon in segs for x, y in kept if min(b, y) - max(a, x) > 0.05]
    lead = max(0.0, lead - kept[0][0]) if kept[0][0] < lead else 0.0
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [exe, "-y", "-v", "error"]
        parts = []
        w, h = size
        for i, (a, b, mon) in enumerate(segs):
            # One seeked input per segment: only the part that is shown gets decoded (on the GPU).
            fi = mapping.get(mon, 0)
            cmd += ["-hwaccel", HWACCEL, "-ss", "%.3f" % max(0.0, a - file_offsets(v)[fi]), "-t", "%.3f" % (b - a),
                    "-i", os.path.join(rec, v["files"][fi])]
            pad = ",tpad=start_duration=%.3f:start_mode=clone" % lead if i == 0 and lead > 0.05 else ""
            parts.append("[%d:v]setpts=PTS-STARTPTS,fps=30,"
                         "scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:-1:-1,setsar=1%s[s%d]"
                         % (i, w, h, w, h, pad, i))
        graph = ";".join(parts) + ";" + "".join("[s%d]" % i for i in range(len(segs))) + \
            "concat=n=%d:v=1:a=0[vout]" % len(segs)
        maps = ["-map", "[vout]"]
        start = 0.0
        if audio is not None:
            voice = os.path.join(tmp, "voice.wav")
            sf.write(voice, audio, 16000, subtype="PCM_16")
            cmd += ["-i", voice]
            maps += ["-map", "%d:a" % len(segs), "-c:a", "aac", "-b:a", "96k"]
        script = os.path.join(tmp, "graph.txt")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(graph)
        # ffmpeg 7+ reads an option from a file with "-/option"; newer builds are dropping -filter_complex_script
        # (the Windows build's ffmpeg still takes the older spelling)
        cmd += ["-/filter_complex" if paths.MAC else "-filter_complex_script", script] + maps
        no_hw = [x for x in cmd if x not in ("-hwaccel", HWACCEL)]
        for base, codec in ((cmd, HW_CODEC), (no_hw, HW_CODEC),
                            (no_hw, ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26"])):
            ok, err = run_ffmpeg(base + codec + ["-pix_fmt", "yuv420p", "-movflags", "+faststart",
                                                 "-t", "%.2f" % sum(b - a for a, b in kept), out_path])
            if ok:
                return True
            print("full preview with %s failed: %s" % (codec[1], err[-1500:]), file=sys.stderr)
    return False


def trail_for(frame, track, monitors):
    """Cursor path in the frame's pixel space over the TRAIL_SECONDS before it, same monitor only."""
    mon = monitors[frame["monitor"]]
    k = frame.get("scale", 1.0)
    pts = []
    for t, x, y in track:
        if frame["t"] - TRAIL_SECONDS <= t <= frame["t"]:
            if mon["left"] <= x < mon["left"] + mon["width"] and mon["top"] <= y < mon["top"] + mon["height"]:
                pts.append(((x - mon["left"]) * k, (y - mon["top"]) * k))
    return pts


def stage(frac, text):
    """Progress line the tray app reads to drive the overlay."""
    print("STAGE %.2f %s" % (frac, text), flush=True)


def make_preview(rec, meta, audio, meta_out, kept):
    """Build preview.mp4. Rendered beside it and swapped in only when it worked, so a failed
    rebuild (the old video open in a player, say) can't leave the old one looking like the new."""
    preview = os.path.join(rec, "preview.mp4")
    tmp = os.path.join(rec, "preview.new.mp4")
    ok = (build_full_preview(rec, meta, audio, tmp, kept=kept)
          or build_preview_video(rec, meta_out, audio, tmp))
    if ok:
        try:
            os.replace(tmp, preview)
        except OSError as e:
            print("couldn't replace preview.mp4 (open in another app?): %r" % e, file=sys.stderr)
            ok = False
    if not ok:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return ok


# ---------- cutting pauses and trims ----------
def kept_intervals(meta, edits):
    """The stretches of the raw recording that end up in the result: everything minus pauses,
    then the trim (given in the result's own timeline) applied on top."""
    K = [(0.0, float(meta["duration"]))]
    for a, b in sorted(meta.get("pauses") or []):
        nxt = []
        for x, y in K:
            if b <= x or a >= y:
                nxt.append((x, y))
                continue
            if a > x:
                nxt.append((x, a))
            if b < y:
                nxt.append((b, y))
        K = nxt
    trim = edits.get("trim")
    if trim:
        s, e = trim
        out, pos = [], 0.0
        for x, y in K:
            L = y - x
            lo, hi = max(s, pos), min(e, pos + L)
            if hi > lo:
                out.append((x + lo - pos, x + hi - pos))
            pos += L
        K = out or K
    return [(round(a, 3), round(b, 3)) for a, b in K if b - a > 0.05]


def remap(t, K):
    """Raw-recording time -> result time, or None if t was cut."""
    pos = 0.0
    for a, b in K:
        if a <= t <= b:
            return round(pos + t - a, 2)
        pos += b - a
    return None


def apply_cuts(meta, audio, K):
    """A copy of meta (frames, clicks, cursor path, duration) and the audio in the result's timeline."""
    out = dict(meta)
    out["frames"] = [dict(f, t=remap(f["t"], K)) for f in meta["frames"] if remap(f["t"], K) is not None]
    out["clicks"] = [dict(c, t=remap(c["t"], K)) for c in meta["clicks"] if remap(c["t"], K) is not None]
    out["track"] = [[remap(t, K), x, y] for t, x, y in meta.get("track", []) if remap(t, K) is not None]
    out["duration"] = round(sum(b - a for a, b in K), 2)
    if out["frames"] and out["frames"][0]["t"] > 0.5:
        out["frames"][0] = dict(out["frames"][0], t=0.0)
    if audio is not None and K:
        parts = [audio[int(a * 16000):int(b * 16000)] for a, b in K]
        audio = parts[0] if len(parts) == 1 else np.concatenate(parts)  # nothing cut: no second copy
    return out, audio


def load_config():
    """The tray app's config.json (vocabulary, paste_images); defaults when it's missing or damaged."""
    try:
        with open(os.path.join(paths.DATA, "config.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def frame_command(rec):
    """The shell command review.md gives for pulling any other moment (`--frame <m:ss>`)."""
    cmd = paths.worker_cmd(rec, ["--frame", "M:SS"])
    return " ".join('"%s"' % c if (" " in c or "\\" in c) else c for c in cmd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rec_dir")
    ap.add_argument("--max-frames", type=int, default=MAX_FRAMES)
    ap.add_argument("--drop-raw", action="store_true", help="delete frames_raw afterwards (no reprocessing)")
    ap.add_argument("--wait", action="store_true",
                    help="load the speech model now, then wait for 'go' on stdin (started when recording starts)")
    ap.add_argument("--download", action="store_true", help="just fetch the speech models, then exit")
    ap.add_argument("--frame", metavar="M:SS", help="write the frame and close-up of any moment, print their paths")
    ap.add_argument("--no-video", action="store_true", help="stop after the paste (tests)")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        # Output goes down a pipe in the system code page; a folder name it can't encode
        # (a username in another script) must not crash the build at the last line.
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    if args.download:
        got = load_models(download=True)
        print("READY", flush=True)
        sys.exit(0 if got else 1)  # nothing loaded = the download failed; the app says so
    rec = os.path.abspath(args.rec_dir)
    import notes
    if args.frame:
        try:
            out = notes.extra_frame(rec, args.frame)
        except (ValueError, OSError) as e:
            print(e, file=sys.stderr)
            sys.exit(2)
        for path in out:
            print(path)
        sys.exit(0 if out else 1)
    T = time.monotonic()
    cfg = load_config()

    models = []
    if args.wait:
        models = load_models()
        print("READY", flush=True)
        if sys.stdin.readline().strip() != "go":
            return
        T = time.monotonic()
    with open(os.path.join(rec, "events.json"), encoding="utf-8") as fh:
        meta = json.load(fh)

    try:
        with open(os.path.join(rec, "edits.json"), encoding="utf-8") as fh:
            edits = json.load(fh)
    except (OSError, ValueError):
        edits = {}
    global FFMPEG_TIMEOUT
    FFMPEG_TIMEOUT = max(900, int(6 * float(meta.get("duration") or 0)))  # an hour's recording gets six
    audio = mono_audio(rec)
    kept = kept_intervals(meta, edits)
    meta_raw = meta
    meta, audio = apply_cuts(meta_raw, audio, kept)  # everything below is in the result's timeline
    stage(0.08, "Transcribing your voice")

    # 1. Transcript, word-timed
    vocab = vocabulary(cfg)
    if audio is None or not len(audio):
        words, model_used = [], "no audio"
    else:
        try:
            words, model_used = transcribe_race(audio, models or load_models(), vocab)
        except Exception as e:  # no speech model (offline first run, blocked download): still deliver the frames
            print("transcription unavailable: %r" % e, file=sys.stderr)
            words, model_used = [], "unavailable (the speech model didn't load)"
    segments = phrases(words)
    with open(os.path.join(rec, "transcript.txt"), "w", encoding="utf-8") as fh:
        for s in segments:
            fh.write("[%s] %s\n" % (fmt(s["start"]), s["text"]))
    t_speech = time.monotonic() - T
    stage(0.6, "Picking the key moments")

    # 2. Notes and frames: this is what gets pasted
    try:
        n_img = int(cfg.get("paste_images", notes.PASTE_IMAGES))
    except (TypeError, ValueError):
        n_img = notes.PASTE_IMAGES
    paste = notes.build(rec, meta, meta_raw, kept, words, ffmpeg_exe(), model_used, max_images=max(0, n_img),
                        frame_cmd=frame_command(rec))
    t_paste = time.monotonic() - T
    print("PASTE %s" % json.dumps({"files": len(paste["files"]), "seconds": round(t_paste, 2)}), flush=True)

    # 3. The video, after the paste: chats don't watch it, but it's there to replay (History, files)
    has_video = False
    if not args.no_video:
        try:
            has_video = make_preview(rec, meta_raw, audio, meta, kept)
        except Exception as e:
            print("preview video failed: %r" % e, file=sys.stderr)
    t_video = time.monotonic() - T

    if args.drop_raw:
        shutil.rmtree(os.path.join(rec, "frames_raw"), ignore_errors=True)
    with open(os.path.join(rec, "result.json"), "w", encoding="utf-8") as fh:
        json.dump({"duration": meta["duration"], "kept": kept, "trim": edits.get("trim"),
                   "video": bool(has_video), "notes": paste["notes"], "frames": paste["frames"],
                   "images": len(paste["images"]), "model": model_used,
                   "seconds": {"speech": round(t_speech, 2), "paste": round(t_paste, 2), "video": round(t_video, 2)}},
                  fh)
    if not has_video and not args.no_video:
        print("no preview video could be built", file=sys.stderr)
    stage(1.0, "Done in %.1fs" % (time.monotonic() - T))
    print("DONE %s" % os.path.join(rec, "review.md"), flush=True)
    # The losing transcription may still be running in a native thread; don't wait for it.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
