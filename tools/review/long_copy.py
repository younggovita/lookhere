"""Make a LONG test recording from a COPY of a saved one, and check a long paste.

    python -I tools\\review\\long_copy.py make <recording> <dest_dir> <repeats>
    python -I tools\\review\\long_copy.py check <built_copy> <single_built_copy> <repeats>

make:  copies the recording (minus outputs and screen videos) to <dest_dir>, writes audio.wav as the voice
       played <repeats> times back to back (block by block, never all in memory) and repeats frames, clicks
       and the cursor track with each repeat's time offset, so every repeat has its own moments. The source
       is only read. Then build it (rebuild.py with --exe=..., or process.py <dest_dir> --no-video).
check: reads the built copy's transcript.txt / message.txt and prints: note times in order?, doubled
       words (the same word twice in a row, compared with how often that happens in the single build),
       words per repeat (each repeat should hold about the same number as the single build), and the
       word pairs around every multiple of 5 minutes (where the pieces join).
"""
import json
import os
import re
import shutil
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass

OUTPUTS = {"notes.txt", "message.txt", "paste.json", "result.json", "review.md", "recording.md",
           "transcript.txt", "preview.mp4", "preview.jpg", "preview.new.mp4", "frames"}


def make(src, dst, reps):
    import soundfile as sf
    if os.path.exists(dst):
        sys.exit("dest exists: " + dst)
    os.makedirs(dst)
    for n in os.listdir(src):
        if n in OUTPUTS or n.endswith((".mkv", ".mp4")) or n == "audio.wav":
            continue
        p = os.path.join(src, n)
        (shutil.copytree if os.path.isdir(p) else shutil.copy2)(p, os.path.join(dst, n))
    with sf.SoundFile(os.path.join(src, "audio.wav")) as f:
        one = f.frames / f.samplerate
        with sf.SoundFile(os.path.join(dst, "audio.wav"), "w", samplerate=f.samplerate, channels=f.channels,
                          subtype=f.subtype) as out:
            for _ in range(reps):
                f.seek(0)
                for block in f.blocks(blocksize=1 << 20, dtype="float32", always_2d=True):
                    out.write(block)
    ev = os.path.join(dst, "events.json")
    m = json.load(open(ev, encoding="utf-8"))
    m.pop("video", None)
    frames, clicks, track = m["frames"], m["clicks"], m.get("track", [])
    m["frames"] = [dict(f, t=round(f["t"] + k * one, 2)) for k in range(reps) for f in frames]
    m["clicks"] = [dict(c, t=round(c["t"] + k * one, 2)) for k in range(reps) for c in clicks]
    m["track"] = [[round(p[0] + k * one, 2)] + list(p[1:]) for k in range(reps) for p in track]
    m["duration"] = round(one * reps, 2)
    json.dump(m, open(ev, "w", encoding="utf-8"))
    print("made %s: %d x %.2f s = %.1f min, %d frames" % (dst, reps, one, one * reps / 60, len(m["frames"])))


def secs(s):
    p = [int(x) for x in s.split(":")]
    return p[0] * 60 + p[1] if len(p) == 2 else p[0] * 3600 + p[1] * 60 + p[2]


def lines(d, name):
    out = []
    for l in open(os.path.join(d, name), encoding="utf-8"):
        mm = re.match(r"\[(\d+(?::\d+)+)\] (.*)", l.strip())
        if mm:
            out.append((secs(mm.group(1)), mm.group(2)))
    return out


def doubled(ls):
    ws = [(t, re.sub(r"[^\w']", "", w).lower()) for t, txt in ls for w in txt.split()]
    return [(t, a) for (t, a), (_, b) in zip(ws, ws[1:]) if a and a == b], len(ws)


def check(d, single, reps):
    tr, tr1 = lines(d, "transcript.txt"), lines(single, "transcript.txt")
    ms = [(t, x) for t, x in lines(d, "message.txt")]
    one = json.load(open(os.path.join(single, "result.json"), encoding="utf-8"))["duration"]
    for name, ls in (("transcript", tr), ("message", ms)):
        ts = [t for t, _ in ls]
        print("%s: %d lines, times in order: %s, last %d s" % (name, len(ls), ts == sorted(ts), ts[-1] if ts else -1))
    dd, n = doubled(tr)
    dd1, n1 = doubled(tr1)
    print("words: long %d, single %d x %d = %d" % (n, n1, reps, n1 * reps))
    print("doubled words: long %d (single build %d x %d = %d): %s" % (len(dd), len(dd1), reps, len(dd1) * reps,
                                                                    [("%d:%02d" % (t // 60, t % 60), w) for t, w in dd]))
    for k in range(reps):
        cnt = sum(len(x.split()) for t, x in tr if k * one <= t < (k + 1) * one)
        print("  repeat %d (%d-%d s): %d words" % (k + 1, k * one, (k + 1) * one, cnt))
    total = one * reps
    for c in range(300, int(total), 300):
        near = [(t, x) for t, x in tr if c - 75 <= t <= c + 75]
        print("around %d:00 (+-75 s, the piece cut is somewhere here):" % (c // 60))
        for t, x in near:
            print("    [%d:%02d] %s" % (t // 60, t % 60, x))


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]), int(sys.argv[4]))
    else:
        check(os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]), int(sys.argv[4]))
