r"""How the pasted notes come out over every saved recording: mid-sentence notes plus guard numbers.

    venv\Scripts\python.exe -I tools\review\notes_stats.py <scratch_dir> [--app=<code dir>] [--label=<name>]
                                                           [--recordings=<dir>] [--only=<name,name>] [--show]

For each recording in recordings\ (the main checkout's when run from a git worktree) it copies the folder
(minus its outputs) to <scratch_dir>\<label>\<recording>, builds the copy with the real worker and a FIXED
word list, and prints one row per recording plus a total:

  notes       note lines in the paste
  mid         notes whose text does not end in . ? or ! (they stop mid-sentence)
  trail       notes ending "..." (the speaker stopped mid-sentence and said nothing for 6 s or more);
              not counted in mid, shown apart so nothing hides behind the dots
  low         notes that start with a lower-case letter (they start mid-sentence)
  maxw/maxs   the longest note, in words and in seconds
  in/out      words from the speech model / words inside notes (must be equal: none lost, none doubled)
  drop        words left out of the pasted text; "bad" = any of them that is not a filler ("um") or a stutter
  order       notes in time order, each starting at its first word's time, words in the order they were said
  img/dup     images attached / pairs of attached images showing the same screen (notes.same_screen)
  refs        note lines that name an image

The word list of each recording is saved once to <scratch_dir>\words\<recording>.json (the real speech race,
run with the main checkout's config.json word list) and reused by every later run, so two runs with different
--app folders (e.g. an old_app.py copy of an older revision and this checkout) differ only by code. --label
names the run's folder (default: the code folder's name). --show also prints each mid-sentence note's text and
why it ended there; that is private recording text: read it locally, never paste it into anything committed.
Recordings are only read. Nothing here records, touches the clipboard or starts the app.
"""
import json
import os
import re
import subprocess
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))
GIT = r"C:\Program Files\Git\cmd\git.exe" if os.name == "nt" else "git"
DUMP = "_notes_dump.json"


def main_checkout():
    """The folder holding recordings\\ and config.json: this one, or the main checkout of a git worktree."""
    if os.path.isdir(os.path.join(APP, "recordings")):
        return APP
    try:
        common = subprocess.run([GIT, "rev-parse", "--git-common-dir"], cwd=APP, capture_output=True,
                                text=True, check=True).stdout.strip()
        return os.path.dirname(os.path.abspath(os.path.join(APP, common)))
    except (OSError, subprocess.CalledProcessError):
        return APP


def opt(name, default=None):
    return next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--%s=" % name)), default)


# ---------- the worker: one build of one copy, run inside the code folder being measured ----------
def worker(code, rec, wpath, cfg):
    sys.path.insert(0, code)
    os.chdir(code)
    import notes
    import process
    if cfg and os.path.exists(cfg):
        with open(cfg, encoding="utf-8") as f:
            data = json.load(f)
        process.load_config = lambda *a, **k: data
    if os.path.exists(wpath):
        with open(wpath, encoding="utf-8") as f:
            saved = json.load(f)
        process.transcribe_race = lambda *a, **k: (saved["words"], saved["model"])
        process.load_models = lambda *a, **k: []
    else:
        real = process.transcribe_race

        def record(*a, **k):
            words, model = real(*a, **k)
            with open(wpath, "w", encoding="utf-8") as f:
                json.dump({"words": words, "model": model}, f)
            return words, model
        process.transcribe_race = record
    group = notes.group_notes

    def dump(words, *a, **k):  # the notes exactly as the build grouped them, for the guard numbers
        out = group(words, *a, **k)
        with open(os.path.join(rec, DUMP), "w", encoding="utf-8") as f:
            json.dump({"words": words, "notes": out, "changes": list(a[0]) if a else list(k.get("changes", ()))}, f)
        return out
    notes.group_notes = dump
    sys.argv = ["process.py", rec, "--no-video"]
    process.main()


# ---------- the numbers ----------
NOTE_LINE = re.compile(r"^\[\d+:\d\d\] ")
REF = re.compile(r"\s+\[(image|same screen)[^\]]*\]")


def bare(word):
    return word.lower().strip(" .,?!;:'\"-")


def ends_sentence(text):
    return text.rstrip(" \"')")[-1:] in ".?!"


def measure(code, rec, show=False):
    sys.path.insert(0, code)
    import notes
    with open(os.path.join(rec, DUMP), encoding="utf-8") as f:
        d = json.load(f)
    words, got = d["words"], d["notes"]
    r = {"notes": len(got), "mid": 0, "trail": 0, "low": 0, "maxw": 0, "maxs": 0.0, "in": len(words),
         "out": sum(len(n["words"]) for n in got), "drop": 0, "bad": 0, "order": True, "img": 0, "dup": 0, "refs": 0}
    flat = [w for n in got for w in n["words"]]
    # a note starts at its first word (or, after a one- or two-word opener said before a long silence, where
    # the sentence gets going) and ends at its last
    r["order"] = (flat == words and all(n["start"] in [w["start"] for w in n["words"][:3]]
                                        and n["end"] == n["words"][-1]["end"] for n in got)
                  and all(a["end"] <= b["start"] + 1e-6 for a, b in zip(got, got[1:])))
    drop_ok = set(notes.FILLERS) | set(notes.STUTTER)
    for i, n in enumerate(got):
        text = n["text"]
        r["maxw"] = max(r["maxw"], len(n["words"]))
        r["maxs"] = max(r["maxs"], n["end"] - n["start"])
        said = [bare(w["word"]) for w in n["words"]]
        kept = [bare(t) for t in text.split()]
        k = 0
        for s in said:  # the text is the words in order with some left out: which ones?
            if k < len(kept) and kept[k] == s:
                k += 1
            else:
                r["drop"] += 1
                r["bad"] += s not in drop_ok
        r["bad"] += len(kept) - k  # text that was never said
        if text[:1].islower():
            r["low"] += 1
        if text.endswith("..."):
            r["trail"] += 1
        elif not ends_sentence(text):
            r["mid"] += 1
            if show:
                nxt = got[i + 1] if i + 1 < len(got) else None
                gap = (nxt["start"] - n["end"]) if nxt else None
                page = [round(c["t"], 1) for c in d.get("changes", []) if n["start"] <= c["t"] <= (nxt["start"] if nxt else 1e9)]
                print("    MID %s  %.1fs %dw  gap after %s  page changes %s\n        %s\n        NEXT: %s" % (
                    notes.fmt(n["start"]), n["end"] - n["start"], len(n["words"]),
                    "%.2fs" % gap if gap is not None else "(last note)", page, text,
                    nxt["text"][:90] if nxt else ""))
    try:
        with open(os.path.join(rec, "paste.json"), encoding="utf-8") as f:
            files = [p for p in json.load(f)["files"] if p.lower().endswith((".jpg", ".png"))]
        sigs = [notes.signature(os.path.join(rec, p)) for p in files]
        r["img"] = len(files)
        r["dup"] = sum(1 for a in range(len(sigs)) for b in range(a + 1, len(sigs)) if notes.same_screen(sigs[a], sigs[b]))
        with open(os.path.join(rec, "message.txt"), encoding="utf-8") as f:
            lines = [l for l in f.read().splitlines() if NOTE_LINE.match(l)]
        r["refs"] = sum(1 for l in lines if "[image " in l)
        spoken = [(l.split("] ", 1)[0][1:], REF.sub("", l).split("] ", 1)[1]) for l in lines]
        spoken = [x for x in spoken if not x[1].startswith("(no talking")]
        if spoken != [(notes.fmt(n["start"]), n["text"]) for n in got]:
            r["order"] = False  # the paste's note lines are not the notes, in order, at their times
    except (OSError, ValueError, KeyError, AttributeError) as e:
        print("    (paste not read: %r)" % e)
    return r


COLS = ("notes", "mid", "trail", "low", "maxw", "maxs", "in", "out", "drop", "bad", "order", "img", "dup", "refs")


def row(name, r):
    cells = ["%.1f" % r[c] if c == "maxs" else ("ok" if r[c] else "BAD") if c == "order" else str(r[c]) for c in COLS]
    print("%-20s" % name + "".join("%7s" % c for c in cells))


def main():
    if "--worker" in sys.argv:
        a = sys.argv[sys.argv.index("--worker") + 1:]
        return worker(a[0], a[1], a[2], a[3] if len(a) > 3 else None)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    scratch = os.path.abspath(args[0])
    code = os.path.abspath(opt("app", APP))
    home = main_checkout()
    recs = os.path.abspath(opt("recordings", os.path.join(home, "recordings")))
    if os.path.commonpath([recs, scratch]) == recs:
        sys.exit("scratch_dir must not be inside recordings")
    label = opt("label", os.path.basename(code))
    only = set(filter(None, (opt("only", "") or "").split(",")))
    show = "--show" in sys.argv
    sys.path.insert(0, HERE)
    import rebuild
    os.makedirs(os.path.join(scratch, "words"), exist_ok=True)
    names = sorted(n for n in os.listdir(recs) if os.path.exists(os.path.join(recs, n, "events.json"))
                   and (not only or n in only))
    print("code: %s\nrecordings: %s (%d)\n" % (code, recs, len(names)))
    print("%-20s" % "recording" + "".join("%7s" % c for c in COLS))
    total = {c: 0 for c in COLS}
    total["order"] = True
    failed = []
    for n in names:
        dst = os.path.join(scratch, label, n)
        rebuild.copy(os.path.join(recs, n), dst)
        p = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--worker", code, dst,
                            os.path.join(scratch, "words", n + ".json"), os.path.join(home, "config.json")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode or not os.path.exists(os.path.join(dst, DUMP)):
            failed.append(n)
            print("%-20s build failed (exit %s): %s" % (n, p.returncode, p.stderr.strip()[-300:]))
            continue
        r = measure(code, dst, show)
        row(n, r)
        for c in COLS:
            if c in ("maxw", "maxs"):
                total[c] = max(total[c], r[c])
            elif c == "order":
                total[c] = total[c] and r[c]
            else:
                total[c] += r[c]
    row("TOTAL (max for max*)", total)
    if failed:
        print("FAILED builds: %s" % ", ".join(failed))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
