r"""Before/after notes side by side, judged from the SPOKEN words, not the pasted text.

    venv\Scripts\python.exe -I tools\review\notes_side.py <scratch_dir> [--a=before] [--b=after] [--text] [--only=<rec>]

Reads <scratch_dir>\<a>\<rec>\_notes_dump.json and <b>\... (written by notes_stats.py, same word lists) and
counts, per recording and side:
  endmid   notes whose last SPOKEN word does not end . ? ! (so a "." made from a comma, or a "..." added
           for a trail-off, still counts: the speaker had not finished the sentence)
  fake     of those, text ends "." anyway (a comma turned into a full stop)
  dots     of those, text ends "..." (a whisper "..." on the word itself is NOT counted here: it is a real
           word ending and goes to endmid only if it is not . ? !)
  ell      notes ending on a speech-model "..." word (hesitation, often not a sentence end)
  startmid notes after a note whose last spoken word did not end . ? ! (they start mid-sentence)
  late     notes stamped more than 0.5 s after their first word
  >25s / >40w  long notes
--text prints each side's notes (PRIVATE recording text: read locally, never commit or paste it).
"""
import json
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass


def opt(name, default=None):
    return next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--%s=" % name)), default)


def full(word):
    return word.strip().rstrip("\"')")[-1:] in ".?!"


def stats(notes):
    r = dict(n=len(notes), endmid=0, fake=0, dots=0, ell=0, startmid=0, late=0, long_s=0, long_w=0)
    for i, n in enumerate(notes):
        last = n["words"][-1]["word"].strip()
        if not full(last):
            r["endmid"] += 1
            if n["text"].endswith("..."):
                r["dots"] += 1
            elif n["text"][-1:] in ".?!":
                r["fake"] += 1
        if last.endswith("...") or last.endswith("…"):
            r["ell"] += 1
        if i and not full(notes[i - 1]["words"][-1]["word"]):
            r["startmid"] += 1
        if n["start"] - n["words"][0]["start"] > 0.5:
            r["late"] += 1
        r["long_s"] += n["end"] - n["start"] > 25
        r["long_w"] += len(n["words"]) > 40
    return r


def fmt(t):
    return "%d:%04.1f" % (t // 60, t % 60)


def main():
    scratch = [a for a in sys.argv[1:] if not a.startswith("--")][0]
    a, b = opt("a", "before"), opt("b", "after")
    only = opt("only")
    cols = ("n", "endmid", "fake", "dots", "ell", "startmid", "late", "long_s", "long_w")
    print("%-20s %s" % ("recording", "  ".join("%13s" % c for c in cols)))
    tot = {s: {c: 0 for c in cols} for s in (a, b)}
    for rec in sorted(os.listdir(os.path.join(scratch, b))):
        if only and rec != only:
            continue
        sides = {}
        for s in (a, b):
            p = os.path.join(scratch, s, rec, "_notes_dump.json")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    sides[s] = json.load(f)["notes"]
        if len(sides) < 2:
            continue
        ra, rb = stats(sides[a]), stats(sides[b])
        for s, r in ((a, ra), (b, rb)):
            for c in cols:
                tot[s][c] += r[c]
        print("%-20s %s" % (rec, "  ".join("%6s->%-6s" % (ra[c], rb[c]) for c in cols)))
        if "--text" in sys.argv:
            for s in (a, b):
                print("  --- %s" % s)
                ns = sides[s]
                for i, n in enumerate(ns):
                    flags = []
                    if not full(n["words"][-1]["word"]):
                        flags.append("ENDMID")
                    if i and not full(ns[i - 1]["words"][-1]["word"]):
                        flags.append("STARTMID")
                    if n["start"] - n["words"][0]["start"] > 0.5:
                        flags.append("LATE %.1fs (first word %s)" % (n["start"] - n["words"][0]["start"],
                                                                      fmt(n["words"][0]["start"])))
                    print("   [%s %4.1fs %2dw] %s%s" % (fmt(n["start"]), n["end"] - n["start"], len(n["words"]),
                                                       n["text"], "  <" + "; ".join(flags) + ">" if flags else ""))
    print("%-20s %s" % ("TOTAL", "  ".join("%6s->%-6s" % (tot[a][c], tot[b][c]) for c in cols)))


if __name__ == "__main__":
    main()
