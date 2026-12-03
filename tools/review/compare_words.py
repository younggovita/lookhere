r"""Word-level diff of two transcripts (word lists saved by speech_bench.py --words).

    venv\Scripts\python.exe -I tools\review\compare_words.py <before.json> <after.json> [--show N]

Words are compared as text, lowercased with edge punctuation stripped, window by window in time
(difflib on each window's words, so a recording that repeats itself can't match the wrong repeat).
Prints: word counts, identical-run %, words only before / only after, how many matched words moved in
time (median / max |start delta| seconds), and the first N differences. Exit 0 always (it measures).
"""
import argparse
import difflib
import json
import re
import statistics
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass


def norm(w):
    return re.sub(r"^\W+|\W+$", "", w["word"].lower())


WINDOW, MARGIN = 120.0, 10.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--show", type=int, default=12)
    a = ap.parse_args()
    A, B = json.load(open(a.before, encoding="utf-8")), json.load(open(a.after, encoding="utf-8"))
    # Aligned window by window (the "before" words that START in a 120 s window against the "after"
    # words within 10 s of it), so a recording that repeats itself (a long synthetic one) can't be
    # matched against the wrong repeat.
    ma, mb, diffs, deltas, moved = set(), set(), [], [], []
    end = max([w["start"] for w in A] + [w["start"] for w in B] + [0]) + 1
    t = 0.0
    while t < end:
        ia = [i for i, w in enumerate(A) if t <= w["start"] < t + WINDOW]
        ib = [j for j, w in enumerate(B) if t - MARGIN <= w["start"] < t + WINDOW + MARGIN]
        if ia:
            sm = difflib.SequenceMatcher(None, [norm(A[i]) for i in ia], [norm(B[j]) for j in ib], autojunk=False)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal":
                    for k in range(i2 - i1):
                        ma.add(ia[i1 + k])
                        mb.add(ib[j1 + k])
                        deltas.append(abs(A[ia[i1 + k]]["start"] - B[ib[j1 + k]]["start"]))
                        if deltas[-1] > 1:
                            moved.append((A[ia[i1 + k]], B[ib[j1 + k]]))
                elif i2 > i1:
                    diffs.append((tag, " ".join(w["word"] for w in A[ia[i1]:ia[i2 - 1] + 1]),
                                  " ".join(B[j]["word"] for j in ib[j1:j2]), A[ia[i1]]["start"]))
        t += WINDOW
    only_a = len(A) - len(ma)
    only_b = len(B) - len(mb)
    print("words before %d, after %d; identical %d (%.2f%% of before); only-before %d, only-after %d"
          % (len(A), len(B), len(ma), 100.0 * len(ma) / max(1, len(A)), only_a, only_b))
    if deltas:
        print("matched words' start time differs: median %.3f s, max %.3f s, >0.1 s: %d, >1 s: %d"
              % (statistics.median(deltas), max(deltas), sum(d > 0.1 for d in deltas), sum(d > 1 for d in deltas)))
    for tag, x, y, t in diffs[:a.show]:
        print("  @%.1fs %s: %r -> %r" % (t, tag, x[:100], y[:100]))
    for x, y in moved[:a.show]:
        print("  moved %r: %.2f-%.2f -> %.2f-%.2f" % (x["word"], x["start"], x["end"], y["start"], y["end"]))


if __name__ == "__main__":
    main()
