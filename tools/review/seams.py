"""Where a long copy's voice track was cut into pieces, and what the transcript says at each cut.

    python -I tools\\review\\seams.py <built_long_copy> <single_built_copy> [--window=6]

Recomputes process.chunk_plan on the copy's audio (same code as the worker, so the same cuts), then for every cut
prints the long transcript's phrases within +-window seconds and the phrases the single (one-piece) build has at
the same moment of the repeated recording (long_copy.py repeats one recording, so time modulo its length lines
them up). Says for each cut whether the same word sits on both sides of it. Prints no names: pipe the output
through your own redaction before pasting transcript text anywhere public.
"""
import json
import os
import re
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def lines(d):
    out = []
    for l in open(os.path.join(d, "transcript.txt"), encoding="utf-8"):
        m = re.match(r"\[(\d+(?::\d+)+)\] (.*)", l.strip())
        if m:
            p = [int(x) for x in m.group(1).split(":")]
            out.append((p[-1] + 60 * p[-2] + (3600 * p[0] if len(p) == 3 else 0), m.group(2)))
    return out


def norm(w):
    return re.sub(r"[^\w']", "", w).lower()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    win = float(next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--window=")), 6))
    long_d, one_d = os.path.abspath(args[0]), os.path.abspath(args[1])
    import process
    audio = process.mono_audio(long_d)
    plan = process.chunk_plan(audio)
    one = json.load(open(os.path.join(one_d, "result.json"), encoding="utf-8"))["duration"]
    tr, tr1 = lines(long_d), lines(one_d)
    cuts = [(p["cut"] / process.SR, p["overlap"]) for p in plan if p["cut"] is not None]
    print("%d pieces, %d cuts, %d overlap seams; piece lengths s: %s" % (
        len(plan), len(cuts), sum(o for _, o in cuts), [round((p["b"] - p["a"]) / process.SR) for p in plan]))
    doubled = 0
    for c, over in cuts:
        before = [x for t, x in tr if c - win <= t < c]
        after = [x for t, x in tr if c <= t <= c + win]
        m = c % one
        ref = [x for t, x in tr1 if m - win <= t <= m + win]
        a = norm(before[-1].split()[-1]) if before else ""
        b = norm(after[0].split()[0]) if after else ""
        hit = bool(a) and a == b
        doubled += hit
        print("cut %d:%04.1f (%.1f s into the recording)%s%s\n   long : %s || %s\n   one  : %s" % (
            c // 60, c % 60, m, " OVERLAP" if over else "", "  <-- same word both sides" if hit else "",
            " / ".join(before), " / ".join(after), " / ".join(ref)))
    print("cuts with the same word on both sides: %d of %d" % (doubled, len(cuts)))


if __name__ == "__main__":
    main()
