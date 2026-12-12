r"""Find shared word runs between text you plan to publish and Morgan's PRIVATE recordings.

Usage (main checkout's venv, -I):
  python -I tools\review\private_overlap.py <added_text_file> <recordings_dir> [--n 5] [--show]

<added_text_file>: e.g. `git diff <base> HEAD | grep '^+'` plus the commit message.
Reads transcript.txt / recording.md / notes.txt / message.txt in every recording (read-only).
Prints, per shared run of N+ words that is not all filler/stop words: the recording name and the
run length. --show also prints the run itself: PRIVATE, read locally, never paste into the repo or
a report beyond a few words of evidence.
The repo is public, so any hit that is not everyday filler should be reworded with made-up content.
"""
import os, re, sys

sys.stdout.reconfigure(encoding="utf-8")
FILLER = set("""a an the and or but so to of in on at for with is it it's its this that that's i i'm
i've you we they he she be was were are am do did does just like um uh yeah okay ok so then there
there's here what which who when where how if not no yes my your our me us them have has had can
could would should will want go going get got one thing things kind sort really very also as from
by up out about into all some any more now let's let know think see look""".split())
TEXT_FILES = ("transcript.txt", "recording.md", "notes.txt", "message.txt")


def words(s):
    return re.findall(r"[a-z0-9']+", s.lower().replace("’", "'"))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    n = 5
    for a in sys.argv[1:]:
        if a.startswith("--n"):
            n = int(a.split("=")[1]) if "=" in a else n
    show = "--show" in sys.argv
    added = words(open(args[0], encoding="utf-8", errors="replace").read())
    grams = {}
    for i in range(len(added) - n + 1):
        g = tuple(added[i:i + n])
        if all(w in FILLER for w in g):
            continue
        grams.setdefault(g, i)
    hits = 0
    for rec in sorted(os.listdir(args[1])):
        d = os.path.join(args[1], rec)
        if not os.path.isdir(d):
            continue
        src = []
        for f in TEXT_FILES:
            p = os.path.join(d, f)
            if os.path.exists(p):
                src += words(open(p, encoding="utf-8", errors="replace").read())
        srcset = set(tuple(src[i:i + n]) for i in range(len(src) - n + 1))
        found = sorted(set(g for g in grams if g in srcset), key=lambda g: grams[g])
        # merge consecutive hits into runs
        runs, cur = [], None
        for g in found:
            i = grams[g]
            if cur and i <= cur[1] + 1:
                cur[1] = i
            else:
                cur = [i, i]
                runs.append(cur)
        for a, b in runs:
            hits += 1
            L = b - a + n
            print(f"HIT {rec}: {L} shared words" + (f": {' '.join(added[a:a+L])}" if show else ""))
    print(f"{hits} shared run(s) of {n}+ non-filler words")


if __name__ == "__main__":
    main()
