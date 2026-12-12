r"""Edge cases for notes.group_notes, old code vs new, on MADE-UP transcripts only.

    venv\Scripts\python.exe -I tools\review\notes_edge.py [--old=<old_app.py copy>] [--case=<name>]

Prints, per case, the notes each revision makes (time, seconds, text) and flags:
  MIDEND  the note's last spoken word does not end . ? ! (text may still end "." or "...": shown as FAKE./DOTS)
  FAKE.   text ends "." but the speaker's last word did not
  LATE    the note is stamped after its first word was spoken
  LOST    words in != words in notes
"""
import importlib.util
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))


def load(code, name):
    sys.path.insert(0, code)
    spec = importlib.util.spec_from_file_location(name, os.path.join(code, "notes.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    sys.path.remove(code)
    return m


def said(*parts, step=0.4):
    out, t = [], 0.0
    for p in parts:
        if isinstance(p, (int, float)):
            t += p
            continue
        for w in p.split():
            out.append({"word": " " + w, "start": round(t, 2), "end": round(t + step * 0.75, 2), "probability": 0.9})
            t += step
    return out


CASES = {
    "no_punct_60s": (said("we go to the page and then we click on the thing " * 20), ()),
    "no_punct_pauses": (said("we go to the page and then", 1.5, "we click on the thing and it opens up a menu " * 4,
                             3.0, "and that is where the problem is " * 3), ()),
    "one_long_sentence_90s": (said("I want the fence to look like this, with posts along the front and a gate inside, " * 9
                                   + "and that is all."), ()),
    "one_long_no_comma_70s": (said("I want the fence to look like this with posts along the front and a gate inside " * 9
                                   + "and that is all."), ()),
    "single_word": (said("Hello."), ()),
    "single_word_nopunct": (said("hello"), ()),
    "silence": ([], ()),
    "abbrev": (said("Use a serif, e.g. this one, vs. the plain one.", 1.2, "It is version 1.0.1 now.", 1.2,
                    "Plan B. Then we try option A. And it works.", 0.3, "We need it by 3. 30 pm today."), ()),
    "plan_b_long": (said("For this one we go with " + "the big wide round table " * 3 + "plan B.", 1.2,
                         "Then the second one is " + "the small square stool " * 3 + "with a dot."), ()),
    "questions": (said("Can you see this?", 1.2, "Why does it jump when I scroll past the photo on the right?", 1.2,
                       "Is it the padding or the margin?"), ()),
    "and_but_openers": (said("This is the first part of what I want to change in the layout here.", 1.2,
                             "And this one goes on the left.", 1.2, "But not this one, which stays.", 1.2,
                             "So that is it."), ()),
    "whisper_ellipsis": (said("So I go over here and then... the menu opens and then it", 0.4,
                              "jumps to the top for some reason... which is weird because it should stay.", 1.5,
                              "Next thing is the colour."), ()),
    "chinese": (said("我想把这个按钮移到右边。", 1.5, "然后这个颜色要更深一点，", 0.3, "像这样。", 1.5,
                     "最后保存文件。", step=1.5), ()),
    "spanish": (said("¿Puedes ver esto?", 1.2, "Quiero que el botón esté aquí, a la derecha.", 1.2, "Gracias."), ()),
    "rapid_pages": (said("I go to this page, then this one, then this one, then back to this one and then here, "
                         "and this is where it breaks.", 1.5, "Then I close it."),
                    [{"t": t} for t in (1, 2, 3, 4, 5, 6, 7, 8)]),
    "ellipsis_long": (said("So I go over to the settings page and look for the option that changes the colour and then...", 1.3,
                           "the menu opens up and it jumps to the top of the page for some reason."), ()),
    "pm_mid_sentence": (said("The meeting with the sales people about the new homepage layout is at 5 p.m.", 1.3,
                             "tomorrow in the big room."), ()),
    "pause_mid_sentence_7s": (said("The thing I want to show you is", 7.0, "this weird gap under the header."), ()),
}


def ends_full(word):
    return word.strip().rstrip("\"')")[-1:] in ".?!"


def show(mod, label, ws, ch):
    try:
        out = mod.group_notes(ws, ch)
    except Exception as e:  # noqa
        print("   %s CRASH %r" % (label, e))
        return
    flat = [w for n in out for w in n["words"]]
    flags = [] if flat == ws else ["LOST"]
    print("   %s %d notes%s" % (label, len(out), " " + " ".join(flags) if flags else ""))
    for n in out:
        f = []
        if not ends_full(n["words"][-1]["word"]):
            f.append("MIDEND")
            if n["text"].endswith("..."):
                f.append("DOTS")
            elif n["text"][-1:] == ".":
                f.append("FAKE.")
        if n["start"] > n["words"][0]["start"] + 0.01:
            f.append("LATE(+%.1fs)" % (n["start"] - n["words"][0]["start"]))
        print("      [%5.1f %4.1fs %3dw] %s%s" % (n["start"], n["end"] - n["start"], len(n["words"]),
                                                n["text"][:110] + ("…" if len(n["text"]) > 110 else ""),
                                                "   <" + " ".join(f) + ">" if f else ""))


def main():
    old = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--old=")), None)
    only = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--case=")), None)
    new = load(APP, "notes_new")
    oldm = load(old, "notes_old") if old else None
    for name, (ws, ch) in CASES.items():
        if only and name != only:
            continue
        print("== %s (%d words, %.1f s)" % (name, len(ws), (ws[-1]["end"] - ws[0]["start"]) if ws else 0))
        if oldm:
            show(oldm, "OLD", ws, ch)
        show(new, "NEW", ws, ch)


if __name__ == "__main__":
    main()
