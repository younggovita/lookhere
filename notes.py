"""The paste: timed notes of what was said, each with the frames from that moment and one starred
frame to look at. Chats can't watch a video (none of the test runs opened the MP4), so the paste is
text plus the starred frames as image attachments; the video is still made, after the paste.

The note grouping, the frame anchors (pointing words, clicks, page changes, the cursor stopping)
and the starring follow Mahon's Lookhere v2 (pastagotsauce/lookhere, engine/lookhere_engine/packet.py),
rebuilt on this app's recording: frames already captured during the recording are used where one
is close enough, and the screen video fills in the rest.

Writes into the recording folder:
  frames/NN_full.jpg  the whole monitor, long edge 1568 px, cursor and clicks marked, time stamped
  frames/NN_zoom.jpg  960x540 close-up around the cursor at full resolution, for reading small UI
  review.md           every note with its frames, for tools that open files (Claude Code, Codex)
  message.txt         the text that goes on the clipboard
  notes.txt           the same text as a file: chat apps that take only the files from a paste still get it
  paste.json          what goes on the clipboard: notes.txt, then the starred frames
"""
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import paths

LONG_EDGE = 1568
ZOOM = (960, 540)
TRAIL = 2.0
POINTING = {"this", "here", "these", "that", "those", "there"}
STRONG_POINTING = {"this", "here", "these"}
NOT_POINTING_AFTER = {"is", "are", "was", "we", "you", "i"}  # "here is what I want", "here we go": not pointing  # tried first: "that" is usually just a conjunction
MAX_GAP = 8.0       # seconds a note may go without a frame
RAW_NEAR = 0.6      # a frame captured during the recording this close to a moment stands in for it
RETRACTED = re.compile(r"\b(never ?mind|scratch that|forget (that|it)|ignore (that|it)|not that one)\b", re.I)
CLICK_AFTER = 5.0   # s: a click this soon after "this"/"here" is what they were pointing at
MORE_EVERY = 12.0   # s of note per starred frame: a note twice this long may star two moments
MORE_APART = 3.0    # s: two starred frames of one note are at least this far apart
PASTE_IMAGES = 9    # starred frames attached to the paste; with notes.txt that's 10 files, about ChatGPT's limit


def fmt(t):
    t = int(max(0.0, t))
    return "%d:%02d" % (t // 60, t % 60)


def parse_time(s):
    """'1:23', '83', '83.5' or '1:02:03' -> seconds."""
    parts = [float(p) for p in str(s).strip().split(":")]
    t = 0.0
    for p in parts:
        t = t * 60 + p
    return t


def word_key(w):
    return w["word"].lower().strip(".,?!'\"")


# ---------- grouping speech into notes ----------
def page_key(title):
    """A window title without unread counts ("(24) Pinterest" == "Pinterest")."""
    return re.sub(r"^\(\d+\)\s*", "", title or "").strip()


def windows_of(meta):
    """[{t, title}] each time the window in front changed, from the titles logged with frames and clicks."""
    seen = sorted([(f["t"], f.get("window")) for f in meta["frames"]] +
                  [(c["t"], c.get("window")) for c in meta["clicks"]], key=lambda x: x[0])
    out, last = [], None
    for t, title in seen:
        if title and page_key(title) != last:
            out.append({"t": t, "title": title})
            last = page_key(title)
    return out


def page_changes(windows, settle=2.0):
    """Times the page in front really changed; a burst within `settle` s counts once, as its last page."""
    out = []
    for i, w in enumerate(windows):
        if i == 0 or w["t"] <= 0.5:
            continue
        if out and w["t"] - out[-1]["last_t"] < settle:
            out[-1] = dict(w, last_t=w["t"])
        else:
            out.append(dict(w, last_t=w["t"]))
    return out


def _ends_sentence(w):
    return w["word"][-1:] in ".?!"


def _ends_clause(w):
    return w["word"][-1:] in ".?!,;:"


def _bare(word):
    return word.lower().strip(" .,?!;:'\"-")


# a full stop that does not end a sentence
ABBREV = {"e.g.", "i.e.", "vs.", "mr.", "mrs.", "ms.", "dr.", "st.", "approx."}
# words the speech model capitalises after a comma when it has really started a new sentence ("..., But when")
OPENERS = {"but", "and", "so", "then", "also", "now", "okay", "ok", "well", "however", "because", "or", "yeah",
           "anyway", "alright"}
JOINERS = OPENERS | {"which", "where", "when", "while", "if", "like"}
NOTE_CAP = 25.0      # s: sentences are gathered into a note up to this long
SENTENCE_CAP = 32.0  # s: one sentence stays whole up to this long; a longer one is cut at its best pause or comma
HARD_GAP = 6.0       # s of silence: always a new note, even inside a sentence


def sentence_end(words, i):
    """How words[i] ends a sentence: "full" (. ? !, also inside closing quotes), "soft" (a comma before a
    capitalised opener: the speech model began a new sentence without a full stop), or None. Not ends:
    abbreviations ("e.g."), an initial before a name ("J. Smith"), "etc." before a lower-case word, and a
    number split at its decimal point ("1." "5")."""
    t = words[i]["word"].strip().rstrip("\"')]\u201d\u2019")
    nxt = words[i + 1]["word"].strip().lstrip("\"'([\u201c\u2018") if i + 1 < len(words) else ""
    if t[-1:] in "?!":
        return "full"
    if t[-1:] == ".":
        low = t.lower()
        if (low in ABBREV or (low == "etc." and nxt[:1].islower())
                or (len(t) == 2 and t[0].isupper() and t[0] != "I" and nxt[:1].isupper())
                or (t[:-1].isdigit() and nxt[:1].isdigit())):
            return None
        return "full"
    if t[-1:] == "," and nxt[:1].isupper() and _bare(nxt) in OPENERS:
        return "soft"
    return None


FILLERS = {"um", "uh", "erm", "er", "uhm", "hmm", "mm", "mhm"}
# words whose doubling is a stutter, never meant ("the the"); "that that", "had had", "no no" can be meant
STUTTER = {"the", "a", "an", "i", "to", "and", "of", "in", "on", "it", "is", "we", "you", "so", "for", "with", "my"}


def clean_text(words, capital=True):
    """The words of a note as clean text: fillers ("um", "uh") and stutters ("the the") dropped, first
    letter capitalised when the note starts a sentence. Stutters only of words never doubled on purpose. Only the text changes: the words and their times stay as heard."""
    out, opens = [], False
    for w in words:
        word = w["word"].strip()
        bare = word.lower().strip(".,?!;:'\"-")
        if bare in FILLERS:
            if out and word[-1:] in ".?!" and out[-1][-1:] not in ".?!,;:":
                out[-1] += word[-1]  # "...that out um." keeps its full stop
            elif out and out[-1][-1:] in ".?!" and word[:1].isupper():
                opens = True  # "It works. Um, so we ..." -> "It works. So we ...": the next word opens the sentence
            continue
        if opens:
            word, opens = word[:1].upper() + word[1:], False
        if (out and out[-1][-1:].isalnum() and out[-1].lower() in STUTTER
                and out[-1].lower() == word.lower().rstrip(".,?!;:")):
            if word[-1:] in ".?!,;:":
                out[-1] = word  # "the the." -> "the."
            continue
        out.append(word)
    text = " ".join(out) or " ".join(w["word"] for w in words)  # a note that was only "um." stays as said
    return text[:1].upper() + text[1:] if capital else text


def _unit(ws, kind, start=None):
    return {"words": ws, "kind": kind, "start": ws[0]["start"] if start is None else start, "end": ws[-1]["end"]}


def _by_pauses(ws):
    """Speech with no punctuation at all has no sentences to keep whole: cut it at its pauses (1 s+ once
    the piece is 15 s, 2.5 s+ once it is 6 s) and at the 25 s cap."""
    out, cur = [], []
    for w in ws:
        if cur:
            dur = cur[-1]["end"] - cur[0]["start"]
            gap = w["start"] - cur[-1]["end"]
            if gap >= 1.0 and dur >= 6 and (gap >= 2.5 or dur >= 15):
                out.append(cur)
                cur = []
            elif w["end"] - cur[0]["start"] > NOTE_CAP:
                k = _cap_split(cur)
                out.append(cur[:k + 1])
                cur = cur[k + 1:]
        cur.append(w)
    return out + ([cur] if cur else [])


def _split_long(ws):
    """One sentence longer than SENTENCE_CAP, cut into as few pieces as fit: each cut at the best place
    near an even share, a long pause first, then a comma (better still before "and", "but", "so")."""
    out, a = [], 0
    while True:
        dur = ws[-1]["end"] - ws[a]["start"]
        if dur <= SENTENCE_CAP or len(ws) - a < 6:
            return out + [ws[a:]]
        target = dur / int(np.ceil(dur / SENTENCE_CAP))
        best = None
        for k in range(a + 2, len(ws) - 3):  # at least 3 words either side
            first = ws[k]["end"] - ws[a]["start"]
            if first > SENTENCE_CAP:
                break
            gap = ws[k + 1]["start"] - ws[k]["end"]
            clause = _ends_clause(ws[k])
            score = (2 * min(gap, HARD_GAP) + (2 if clause else 0)
                     + (1 if clause and _bare(ws[k + 1]["word"]) in JOINERS else 0)
                     - 1.5 * abs(first - target) / target)
            if best is None or score > best[0]:
                best = (score, k)
        k = best[1] if best else a + 2
        out.append(ws[a:k + 1])
        a = k + 1


def _units(words):
    """The words as the pieces a note is built from, in order. A piece is a whole sentence wherever it
    can be. kind says how it ends: "full"/"soft" a sentence end, "trail" the speaker stopped mid-sentence
    for HARD_GAP s or more, "cut" a sentence too long for one note (or speech with no punctuation), "open"
    the words ran out."""
    sents, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        kind = sentence_end(words, i)
        if kind:
            sents.append((cur, kind))
            cur = []
    if cur:
        sents.append((cur, "open"))
    out = []
    for ws, kind in sents:
        if kind == "open" and not any(_ends_clause(w) for w in ws):
            parts = _by_pauses(ws)
            out += [_unit(p, "cut") for p in parts[:-1]] + [_unit(parts[-1], "open")]
            continue
        parts, cur = [], [ws[0]]
        for a, b in zip(ws, ws[1:]):  # a long silence inside the sentence: they stopped, then picked it up again
            if b["start"] - a["end"] >= HARD_GAP:
                parts.append(cur)
                cur = []
            cur.append(b)
        parts.append(cur)
        units, lead = [], None
        for j, p in enumerate(parts):
            if lead is not None:  # an opener of a word or two said before the silence goes with its sentence,
                # stamped where the sentence gets going; unless the opener points ("This ... is the one"):
                # then its own moment has to stay inside the note
                points = any(word_key(w) in POINTING for w in lead)
                units.append(_unit(lead + p, None, None if points else p[0]["start"]))
                lead = None
            elif len(p) < 3 and j + 1 < len(parts):
                lead = p
            elif len(p) < 3 and units:  # a last word or two after the silence ("... this."): kept with the rest
                units[-1] = _unit(units[-1]["words"] + p, None, units[-1]["start"])
            else:
                units.append(_unit(p, None))
        for j, u in enumerate(units):
            last = j + 1 == len(units)
            body = [w for w in u["words"] if w["start"] >= u["start"]]
            pieces = _split_long(body)
            pieces[0] = u["words"][:len(u["words"]) - len(body)] + pieces[0]
            for m, p in enumerate(pieces):
                end = (kind if last else "trail") if m + 1 == len(pieces) else "cut"
                out.append(_unit(p, end, u["start"] if m == 0 else None))
    return out


def _end_mark(text, kind):
    """A note's last character says how it ended: a soft sentence end (comma before "But ...") reads as a
    full stop, and where the speaker trailed off into a long silence the text does too ("...")."""
    if kind == "soft" and text[-1:] == ",":
        return text[:-1] + "."
    if kind == "trail" and text[-1:] not in ".?!":
        return text.rstrip(",;:- ") + "..."
    return text


def group_notes(words, changes=()):
    """Notes are whole sentences. A new note starts at a sentence end once the note is 12 s long, after
    a pause of 1 s+ once it is 6 s, at a page change once it is 4 s, after 6 s of silence, or when the
    next sentence would take it past 25 s. A pause inside a sentence does not cut it (a breath while
    clicking), with three exceptions: 6 s of silence (the note then ends "..."), a sentence over 32 s
    (cut at its best pause or comma), and speech with no punctuation at all (cut at its pauses). Notes
    under 3 words join the nearer neighbour (if within 6 s)."""
    notes = []  # each a unit: words, kind (how it ends), start, end
    ct = sorted(c["t"] for c in changes)
    ci = 0
    for u in _units(words):
        cur = notes[-1] if notes else None
        if cur is not None and cur["kind"] in ("full", "soft"):
            dur = cur["end"] - cur["start"]
            gap = u["start"] - cur["end"]
            while ci < len(ct) and ct[ci] <= cur["words"][-1]["start"]:
                ci += 1
            paged = ci < len(ct) and ct[ci] <= u["start"]
            if not (gap >= HARD_GAP or dur >= 12 or (gap >= 1.0 and dur >= 6) or (paged and dur >= 4)
                    or u["end"] - cur["start"] > NOTE_CAP):
                notes[-1] = dict(cur, words=cur["words"] + u["words"], kind=u["kind"], end=u["end"])
                continue
        notes.append(u)
    i = 0
    while i < len(notes):
        n = notes[i]
        if len(n["words"]) < 3 and len(notes) > 1:
            gp = n["start"] - notes[i - 1]["end"] if i > 0 and notes[i - 1]["kind"] in ("full", "soft") else None
            gn = notes[i + 1]["start"] - n["end"] if i + 1 < len(notes) and n["kind"] in ("full", "soft") else None

            def span(j):
                return max(n["end"], notes[j]["end"]) - min(n["start"], notes[j]["start"])
            choices = [(g, j) for g, j in ((gp, i - 1), (gn, i + 1)) if g is not None and g < 6 and span(j) <= NOTE_CAP]
            if choices:
                _, j = min(choices)
                a, b = (notes[j], n) if j < i else (n, notes[j])
                notes[j] = dict(a, words=a["words"] + b["words"], kind=b["kind"], end=b["end"])
                del notes[i]
                continue
        i += 1
    return [{"start": n["start"], "end": n["end"], "words": n["words"],
             "text": _end_mark(clean_text(n["words"], capital=i == 0 or notes[i - 1]["kind"] in ("full", "soft")),
                               n["kind"])}
            for i, n in enumerate(notes)]


def _cap_split(cur):
    """Where a note that hit the 25 s cap ends (index of its last word): its last sentence end, else its
    longest pause (0.4 s+), else its last comma, at least 6 s in; else just before the next word."""
    ok = [k for k in range(len(cur) - 1) if cur[k]["end"] - cur[0]["start"] >= 6]
    ends = [k for k in ok if _ends_sentence(cur[k])]
    if ends:
        return ends[-1]
    gap, k = max(((cur[k + 1]["start"] - cur[k]["end"], k) for k in ok), default=(0, None))
    if gap >= 0.4:
        return k
    commas = [k for k in ok if _ends_clause(cur[k])]
    return commas[-1] if commas else len(cur) - 1


# ---------- picking moments ----------
def rest_times(track, move_px=40, still_s=0.5, jitter=6):
    """When the cursor arrived somewhere new and stayed still: they're probably pointing at it."""
    out, last_rest, i = [], None, 0
    while i < len(track):
        j = i
        while j + 1 < len(track) and max(abs(track[j + 1][1] - track[i][1]), abs(track[j + 1][2] - track[i][2])) <= jitter:
            j += 1
        if track[j][0] - track[i][0] >= still_s:
            p = (track[i][1], track[i][2])
            if last_rest is None or np.hypot(p[0] - last_rest[0], p[1] - last_rest[1]) >= move_px:
                out.append(track[i][0] + 0.2)
                last_rest = p
        i = j + 1
    return out


def before_click(t, clicks, since):
    """A click between the word and t changes the screen (often to a page still loading): look just
    before it instead, at what they were pointing at."""
    hit = [c["t"] for c in clicks if since - 0.1 <= c["t"] <= t]
    return max(since, min(hit) - 0.05) if hit else t


def _spread(cands, chosen, slots, min_gap):
    for c in cands:
        if len(chosen) >= slots:
            return
        if all(abs(c["t"] - x["t"]) >= min_gap for x in chosen):
            chosen.append(c)


def draw_moments(frames):
    """(time, monitor) of every frame captured right after a pen stroke."""
    return sorted((f["t"], f["monitor"]) for f in frames if f.get("kind") == "draw")


def last_of_bursts(draws, gap=4.0):
    """One per burst of drawing: its last frame shows every mark of that burst (marks stay on
    screen while drawing is on)."""
    return [d for i, d in enumerate(draws) if i + 1 == len(draws) or draws[i + 1][0] - d[0] > gap]


def note_anchors(lo, hi, note, clicks, rests, changes=(), draws=()):
    """The moments worth a frame in [lo, hi): marks drawn on screen, page changes, clicks, pointing
    words, the cursor stopping; then fill any stretch over MAX_GAP s with nothing."""
    span = (note["end"] - note["start"]) if note else (hi - lo)
    slots = int(min(6, max(3, np.ceil(span / 6.0))))
    ws = note["words"] if note else []
    words = [{"t": before_click(w["start"] + 0.3, clicks, w["start"]), "kind": "word", "label": '"%s"' % word_key(w),
              "strong": word_key(w) in STRONG_POINTING}
             for i, w in enumerate(ws) if word_key(w) in POINTING and lo <= w["start"] + 0.3 < hi
             and not (word_key(w) in ("here", "there") and i + 1 < len(ws) and word_key(ws[i + 1]) in NOT_POINTING_AFTER)]
    chosen = [{"t": t, "kind": "draw", "label": "marks drawn on screen", "monitor": m}
              for t, m in last_of_bursts([d for d in draws if lo <= d[0] < hi])][-2:]
    _spread([w for w in words if w["strong"]][:2], chosen, slots, 1.5)  # "this"/"here": what they point at
    for w in [c for c in changes if lo <= c["last_t"] + 1.0 < hi][:2]:
        if len(chosen) < slots:
            chosen.append({"t": w["last_t"] + 1.0, "kind": "page", "label": "page: %s" % page_key(w["title"])[:60]})
    dedup = []
    for c in (c for c in clicks if lo <= c["t"] < hi):  # a double click is one moment
        if not dedup or c["t"] - dedup[-1]["t"] >= 0.5:
            dedup.append(c)
    room = max(1, min(3, slots - len(chosen)))
    if len(dedup) > room:
        dedup = [dedup[i] for i in sorted(set(np.linspace(0, len(dedup) - 1, room).round().astype(int)))]
    chosen += [{"t": c["t"], "kind": "click", "label": click_label(c), "click": c, "nav": c.get("button") in ("x1", "x2")}
               for c in dedup]
    _spread([w for w in words if w["strong"]], chosen, slots, 1.5)
    _spread([w for w in words if not w["strong"]], chosen, slots, 1.5)
    _spread([{"t": t, "kind": "rest", "label": "cursor stopped"} for t in rests if lo <= t < hi], chosen, slots, 1.5)
    if not chosen:
        mid = (note["start"] + note["end"]) / 2 if note else (lo + hi) / 2
        chosen.append({"t": mid, "kind": "mid", "label": "meanwhile"})
    rank = {"draw": -1, "word": 0, "click": 1, "page": 2, "rest": 3, "mid": 4}
    out = []
    for c in sorted(chosen, key=lambda a: a["t"]):
        if out and c["t"] - out[-1]["t"] < 0.6:  # the same moment twice: keep the more telling one
            if rank.get(c["kind"], 9) < rank.get(out[-1]["kind"], 9):
                out[-1] = c
            continue
        out.append(c)
    a0, a1 = (note["start"], note["end"]) if note else (lo, hi)
    for _ in range(6):
        ts = sorted([a0] + [c["t"] for c in out] + [a1])
        g, a, b = max((b - a, a, b) for a, b in zip(ts, ts[1:]))
        if g <= MAX_GAP:
            break
        out.append({"t": (a + b) / 2, "kind": "mid", "label": "meanwhile"})
    return sorted(out, key=lambda a: a["t"])


def build_entries(notes, clicks, changes, rests, duration):
    """Notes in order, each owning the time up to halfway to its neighbours; a silent stretch of
    6 s or more with clicks or page changes becomes its own entry."""
    entries = []
    if not notes:
        lo = 0.0
        while lo < duration:  # no voice: one entry per 30 s of clicking around
            hi = min(duration, lo + 30.0)
            entries.append({"kind": "silent", "lo": lo, "hi": hi + (0.01 if hi >= duration else 0), "note": None})
            lo = hi
        return entries
    bounds = [0.0]
    for a, b in zip(notes, notes[1:]):
        gap = b["start"] - a["end"]
        if gap >= 6 and any(a["end"] + 0.5 <= c["t"] < b["start"] - 0.5 for c in list(clicks) + [{"t": x["t"]} for x in changes]):
            bounds += [a["end"] + 0.5, None, b["start"] - 0.5]  # None marks the silent entry between
        else:
            bounds.append((a["end"] + b["start"]) / 2)
    bounds.append(duration + 0.01)
    ni, i = 0, 0
    while i < len(bounds) - 1:
        if bounds[i + 1] is None:
            entries.append({"kind": "silent", "lo": bounds[i], "hi": bounds[i + 2], "note": None})
            i += 2
            continue
        entries.append({"kind": "note", "lo": bounds[i], "hi": bounds[i + 1], "note": notes[ni]})
        ni += 1
        i += 1
    return entries


def click_label(c):
    return {"x1": "back button", "x2": "forward button"}.get(c.get("button"), "%s click" % c.get("button", "left"))


def key_rank(a):
    """Lower = more telling as the one frame to look at for a note: where they said "this"/"here",
    then what they clicked or the page they opened. Back/forward buttons say little on their own.
    Marks they drew on screen beat everything: the most deliberate pointing there is."""
    if a["kind"] == "draw":
        return -1
    if a["kind"] == "word" and a.get("strong"):
        return 0
    if a["kind"] == "click" and a.get("nav"):
        return 5
    return {"click": 1, "opened": 1, "page": 2, "word": 3, "rest": 4}.get(a["kind"], 6)


def opened_at(click, changes, duration):
    """When the page a click opened had drawn: a page change within 3 s of the click, plus 1 s;
    otherwise 1.2 s after the click."""
    page = next((c["last_t"] for c in changes if click["t"] < c["last_t"] <= click["t"] + 3.0), None)
    return min(duration, (page + 1.0) if page is not None else click["t"] + 1.2)


SETTLE_MAX = 4.0    # s: how long after a page opened to wait for it to finish drawing
SETTLE_SHARE = 0.9  # take the first frame with this share of the page's most detailed frame


def settle(anchor, frames, clicks, rec):
    """A page that just opened is often still drawing (grey boxes where its pictures will be). Move a
    "page" or "opened" moment to the first frame captured on the same page, before the next click and
    within SETTLE_MAX s, that shows nearly as much as the page ever did in that time. Detail = the
    frame's JPEG size (a drawn page compresses far worse than grey placeholders). Returns the new time."""
    t = anchor["t"]
    stop = min(t + SETTLE_MAX, min([c["t"] for c in clicks if c["t"] > t - 0.3] or [t + SETTLE_MAX]) - 0.05)
    near = [f for f in frames if abs(f["t"] - t) <= RAW_NEAR and f.get("kind") != "click"]
    if not near or stop <= t:
        return t
    first = min(near, key=lambda f: abs(f["t"] - t))
    page, mon = page_key(first.get("window")), first["monitor"]
    run = []
    for f in sorted(frames, key=lambda f: f["t"]):
        if f["t"] < first["t"] or f.get("kind") == "click" or f["monitor"] != mon:
            continue
        if f["t"] > stop or page_key(f.get("window")) != page:
            break
        try:
            run.append((f["t"], os.path.getsize(os.path.join(rec, "frames_raw", f["file"]))))
        except OSError:
            continue
    if len(run) < 2:
        return t
    top = max(s for _, s in run)
    return max(t, next(ft for ft, s in run if s >= SETTLE_SHARE * top))


def signature(path):
    """A tiny grey thumbnail of a rendered frame (its time stamp covered), to spot two images of the same screen."""
    try:
        im = Image.open(path).convert("L").resize((96, 54), Image.BILINEAR)
    except OSError:
        return None
    a = np.asarray(im, np.float32)
    a[:6, :24] = 0
    return a


SAME_SCREEN = 4.0   # mean grey-level difference (0-255) under which two frames show the same screen


UNPOINTED = ("page", "opened")  # moments about the page: anywhere else the cursor position is the point
SAME_SPOT = 200     # px (screen): cursors further apart than this point at different things


def same_screen(a, b):
    return a is not None and b is not None and float(np.abs(a - b).mean()) < SAME_SCREEN


def pick_spread(stars, n, same=None):
    """n of the starred frames, best tier first (where they said "this"/"here", then clicks and new
    pages, then the rest); within a tier that doesn't all fit, spread over the recording.
    same(a, b) -> True skips a frame showing the same screen as one already chosen (the paste points
    its note at that image instead), so every attached image shows something new."""
    if len(stars) <= n and same is None:
        return list(stars)
    chosen = []

    def tier_of(a):
        return a.get("star_rank", key_rank(a))
    for tier in sorted({tier_of(a) for a in stars}):
        group = [a for a in stars if tier_of(a) == tier]
        while group and len(chosen) < n:  # farthest from everything already chosen
            best = max(group, key=lambda a: min([abs(a["t"] - c["t"]) for c in chosen] or [0.0]))
            group.remove(best)
            if same is not None and any(same(best, c) for c in chosen):
                continue
            chosen.append(best)
    return sorted(chosen, key=lambda a: a["t"])


# ---------- images ----------
def font(size, bold=False):
    if paths.MAC:
        try:
            return ImageFont.truetype("/System/Library/Fonts/SFNS.ttf", size)
        except OSError:
            return ImageFont.load_default()
    for name in (["seguisb.ttf"] if bold else []) + ["segoeui.ttf"]:
        p = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name)
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def mark(img, x, y, kind, trail=(), s=None):
    """Draw the cursor path, then a red ring with ticks for a click or a yellow ring for the cursor.
    kind "none": nothing (a frame of marks they drew: a ring would cover them)."""
    if kind == "none":
        return img
    d = ImageDraw.Draw(img)
    s = s or max(1.0, img.width / 1600)
    if len(trail) >= 2:
        n = len(trail)
        for i in range(1, n):
            a = int(60 + 160 * i / n)
            d.line((*trail[i - 1], *trail[i]), fill=(255, 170 - a // 4, 0), width=max(1, int(3 * s)))
    if kind == "click":
        for r, w in ((34, 6), (22, 3)):
            r *= s
            d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 0, 0), width=max(1, int(w * s)))
        d.line((x - 46 * s, y, x - 12 * s, y), fill=(255, 0, 0), width=max(1, int(3 * s)))
        d.line((x + 12 * s, y, x + 46 * s, y), fill=(255, 0, 0), width=max(1, int(3 * s)))
    else:
        r = 16 * s
        d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 200, 0), width=max(1, int(4 * s)))
    return img


def stamp(img, text):
    """The moment's time in the top-left corner, so a frame pasted on its own still says when it is."""
    d = ImageDraw.Draw(img)
    f = font(max(16, img.width // 60), bold=True)
    pad = max(4, img.width // 300)
    w = d.textlength(text, font=f)
    h = f.size * 1.25
    d.rectangle((0, 0, w + pad * 2, h + pad), fill=(0, 0, 0))
    d.text((pad, pad // 2), text, font=f, fill=(255, 255, 255))
    return img


def monitor_at(monitors, x, y):
    for i, m in enumerate(monitors[1:], start=1):
        if m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]:
            return i
    return 1


def cursor_at(track, t):
    """Cursor position at t from the sampled path (the nearest sample)."""
    if not track:
        return None
    i = int(np.searchsorted([p[0] for p in track], t))
    cands = [track[j] for j in (i - 1, i) if 0 <= j < len(track)]
    best = min(cands, key=lambda p: abs(p[0] - t))
    return best[1], best[2]


class Sources:
    """Where a moment's picture comes from: a frame captured during the recording when one is
    close enough, else the screen video of the monitor the cursor was on."""

    def __init__(self, rec, meta, raw_meta, kept, exe):
        self.rec, self.meta, self.raw_meta, self.kept, self.exe = rec, meta, raw_meta, kept, exe
        self._mapping = None
        self.raw_near = RAW_NEAR

    def mapping(self):
        if self._mapping is None:
            import process
            try:
                self._mapping = process.map_outputs(self.exe, self.rec, self.raw_meta)
            except Exception as e:
                print("couldn't match videos to monitors: %r" % e, file=sys.stderr)
                self._mapping = {}
        return self._mapping

    def raw_time(self, t):
        """Result time -> time in the raw recording (pauses and trims put back)."""
        pos = 0.0
        for a, b in self.kept:
            if t <= pos + (b - a):
                return a + (t - pos)
            pos += b - a
        return self.kept[-1][1] if self.kept else t

    def image(self, anchor):
        """(PIL image, cursor x, y in its pixels, monitor index, pixel scale) or None."""
        meta = self.meta
        mons = meta["monitors"]
        click = anchor.get("click")
        pos = (click["x"], click["y"]) if click else cursor_at(meta.get("track", []), anchor["t"])
        mon = monitor_at(mons, *pos) if pos else (meta["frames"][0]["monitor"] if meta["frames"] else 1)
        if anchor.get("monitor") is not None:  # marks drawn: the screen they were drawn on, wherever the cursor went
            mon = anchor["monitor"]
        frames = [f for f in meta["frames"] if f["monitor"] == mon]
        if click:  # the frame captured at that very click
            near = [f for f in frames if f["kind"] == "click" and abs(f["t"] - anchor["t"]) < 0.3]
        else:
            near = [f for f in frames if abs(f["t"] - anchor["t"]) <= self.raw_near and f["kind"] != "click"
                    and not any(min(f["t"], anchor["t"]) < c["t"] < max(f["t"], anchor["t"]) for c in meta["clicks"])]
        if near:
            f = min(near, key=lambda f: abs(f["t"] - anchor["t"]))
            try:
                img = Image.open(os.path.join(self.rec, "frames_raw", f["file"])).convert("RGB")
                k = f.get("scale", 1.0)
                m = mons[f["monitor"]]
                cx, cy = ((pos[0] - m["left"]) * k, (pos[1] - m["top"]) * k) if pos else f["cursor"]
                return img, cx, cy, mon, k
            except OSError:
                pass
        img = self.video_frame(mon, anchor["t"])
        if img is None:
            if not frames:
                return None
            f = min(frames, key=lambda f: abs(f["t"] - anchor["t"]))  # the closest we have
            try:
                img = Image.open(os.path.join(self.rec, "frames_raw", f["file"])).convert("RGB")
            except OSError:
                return None
            k = f.get("scale", 1.0)
        else:
            k = img.width / mons[mon]["width"]
        m = mons[mon]
        cx, cy = ((pos[0] - m["left"]) * k, (pos[1] - m["top"]) * k) if pos else (img.width / 2, img.height / 2)
        return img, cx, cy, mon, k

    def video_frame(self, mon, t):
        v = self.raw_meta.get("video")
        if not v or not self.exe:
            return None
        fi = self.mapping().get(mon)
        if fi is None or fi >= len(v["files"]):
            return None
        offsets = v.get("offsets") or [v["offset"]] * len(v["files"])
        at = self.raw_time(t) - offsets[fi]
        if at < 0:
            return None
        path = os.path.join(self.rec, v["files"][fi])
        for hw in ((["-hwaccel", "videotoolbox"] if paths.MAC else ["-hwaccel", "cuda"]), []):
            try:
                r = subprocess.run([self.exe, "-v", "error", *hw, "-ss", "%.3f" % at, "-i", path, "-frames:v", "1",
                                    "-f", "image2pipe", "-c:v", "bmp", "-"], capture_output=True, timeout=60,
                                   creationflags=paths.NO_WINDOW)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if r.returncode == 0 and r.stdout:
                try:
                    import io
                    return Image.open(io.BytesIO(r.stdout)).convert("RGB")
                except OSError:
                    pass
        return None


def trail_in(track, t, mon, monitors, k):
    m = monitors[mon]
    return [((x - m["left"]) * k, (y - m["top"]) * k) for tt, x, y in track
            if t - TRAIL <= tt <= t and m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]]


def render(src, anchor, n, out_dir, track, monitors):
    """frames/NN_full.jpg and frames/NN_zoom.jpg for one moment. Returns the two names, or None."""
    got = src.image(anchor)
    if got is None:
        return None
    img, cx, cy, mon, k = got
    kind = {"click": "click", "draw": "none"}.get(anchor["kind"], "cursor")
    s = max(1.0, img.width / 1600)
    mark(img, cx, cy, kind, trail_in(track, anchor["t"], mon, monitors, k), s)
    zw, zh = ZOOM
    left = int(min(max(0, cx - zw / 2), max(0, img.width - zw)))
    top = int(min(max(0, cy - zh / 2), max(0, img.height - zh)))
    zoom = img.crop((left, top, left + zw, top + zh))
    full = img
    if max(full.size) > LONG_EDGE:
        q = LONG_EDGE / max(full.size)
        full = full.resize((round(full.width * q), round(full.height * q)), Image.LANCZOS)
    label = fmt(anchor["t"])
    names = ("%02d_full.jpg" % n, "%02d_zoom.jpg" % n)
    stamp(full, label).save(os.path.join(out_dir, names[0]), quality=82)
    stamp(zoom, label + " close-up").save(os.path.join(out_dir, names[1]), quality=85)
    return names


# ---------- building it all ----------
def build(rec, meta, raw_meta, kept, words, exe, model_used, max_images=PASTE_IMAGES, frame_cmd=None):
    """Pick the moments, render their frames, write review.md, message.txt and paste.json.
    Returns {"text", "images"} for the clipboard."""
    out_dir = os.path.join(rec, "frames")
    import shutil
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir)
    duration = float(meta["duration"])
    track = meta.get("track", [])
    windows = windows_of(meta)
    changes = page_changes(windows)
    notes = group_notes(words, changes)
    rests = rest_times(track)
    draws = draw_moments(meta["frames"])
    entries = build_entries(notes, meta["clicks"], changes, rests, duration)
    for en in entries:
        en["anchors"] = note_anchors(en["lo"], en["hi"], en["note"], meta["clicks"], rests, changes, draws)
    # One star per spoken note: where they pointed, or what their click opened. Chosen before
    # rendering, since following a click adds a moment: the page it opened (the clicked thumbnail
    # itself is small and half hidden by the click ring). The whole screen is what gets pasted; a
    # close-up alone can miss the thing beside the cursor and loses the page around it.
    targets = []
    for en in entries:
        if en["kind"] != "note" or not en["anchors"]:
            continue
        best = min(en["anchors"], key=lambda a: (key_rank(a), -a["t"] if a["kind"] == "draw" else a["t"]))
        click = best.get("click") if best["kind"] == "click" and not best.get("nav") else None
        if best["kind"] == "word":  # "something like this" and then a click: what they opened is what they meant
            soon = [c for c in meta["clicks"] if c.get("button") not in ("x1", "x2")
                    and 0 < c["t"] - best["t"] <= CLICK_AFTER]
            click = soon[-1] if soon else None
        target = best
        if click:
            t = opened_at(click, changes, duration)
            target = next((a for a in en["anchors"] if abs(a["t"] - t) < 0.4 and a["kind"] != "click"), None)
            if target is None:
                target = {"t": t, "kind": "opened", "label": "what that click opened"}
                en["anchors"] = sorted(en["anchors"] + [target], key=lambda a: a["t"])
        targets.append((en, best, target))
        # A note is a whole sentence or several, so it can point more than once ("cook these ... like these
        # onions"): every other "this"/"here" keeps its moment too, and the page its click opened.
        en["more"] = []
        for w in [x for x in en["anchors"] if x["kind"] == "word" and x.get("strong") and x is not best]:
            soon = [c for c in meta["clicks"] if c.get("button") not in ("x1", "x2")
                    and 0 < c["t"] - w["t"] <= CLICK_AFTER and c["t"] < en["hi"]]  # a later click is the next note's
            shown = w
            if soon:
                t = opened_at(soon[-1], changes, duration)
                shown = next((x for x in en["anchors"] if abs(x["t"] - t) < 0.4 and x["kind"] != "click"), None)
                if shown is None:
                    shown = {"t": t, "kind": "opened", "label": "what that click opened"}
                    en["anchors"] = sorted(en["anchors"] + [shown], key=lambda x: x["t"])
            en["more"].append((w, shown))
    for en in entries:  # a page that just opened: wait until it has drawn
        for a in en["anchors"]:
            if a["kind"] in ("page", "opened"):
                a["t"] = settle(a, meta["frames"], meta["clicks"], rec)
        en["anchors"].sort(key=lambda a: a["t"])
    flat = [a for en in entries for a in en["anchors"]]
    for i, a in enumerate(flat, start=1):
        a["n"] = i
    src = Sources(rec, meta, raw_meta, kept, exe)
    monitors = meta["monitors"]
    with ThreadPoolExecutor(min(8, os.cpu_count() or 4)) as ex:
        results = list(ex.map(lambda a: render(src, a, a["n"], out_dir, track, monitors), flat))
    for a, names in zip(flat, results):
        a["files"] = names
    _sig = {}

    def sig_of(a):
        name = a["files"][0]
        if name not in _sig:
            _sig[name] = signature(os.path.join(out_dir, name))
        return _sig[name]
    for en, best, target in targets:
        pick = target if target.get("files") else best if best.get("files") else None
        if pick is None:
            have = [a for a in en["anchors"] if a.get("files")]
            pick = min(have, key=lambda a: (key_rank(a), a["t"])) if have else None
        if pick is not None:
            pick["star"] = pick["files"][0]
            # a note they took back ("never mind") goes to the back of the queue for the paste
            pick["star_rank"] = key_rank(best) + (10 if RETRACTED.search(en["note"]["text"]) else 0)
            # a note that went on to click through to another screen gets that screen too: one star per
            # note would leave it out (a long note can be "like this one ... but with a floral border" + click)
            went = [a for a in en["anchors"] if a.get("files") and a is not pick and a["kind"] in ("page", "opened")
                    and a["t"] > pick["t"] and any(a["t"] - 4.0 <= c["t"] <= a["t"] for c in meta["clicks"])]
            for a in reversed(went):
                if not same_screen(sig_of(a), sig_of(pick)):
                    a["star"], a["star_rank"] = a["files"][0], pick["star_rank"] + 0.5
                    break
            # a long note: one star for every MORE_EVERY s of it, the other pointing moments first, then
            # the other pages it clicked through to; never two of one screen, never two within MORE_APART s
            mine = [a for a in en["anchors"] if a.get("star")]
            room = int(np.ceil((en["note"]["end"] - en["note"]["start"]) / MORE_EVERY)) - len(mine)
            for a in [shown if shown.get("files") else w for w, shown in en.get("more", [])] + went:
                if room <= 0:
                    break
                if a.get("star") or not a.get("files") or any(
                        abs(a["t"] - m["t"]) < MORE_APART or same_screen(sig_of(a), sig_of(m)) for m in mine):
                    continue
                a["star"], a["star_rank"] = a["files"][0], pick["star_rank"] + 0.5
                mine.append(a)
                room -= 1
    if not any(a.get("star") for a in flat):  # nothing said: star each stretch's most telling moment
        for en in entries:
            have = [a for a in en["anchors"] if a.get("files")]
            if have:
                best = min(have, key=lambda a: (key_rank(a), a["t"]))
                best["star"] = best["files"][0]
    stars = [a for a in flat if a.get("star")]

    def where(a):
        return (a["click"]["x"], a["click"]["y"]) if a.get("click") else cursor_at(track, a["t"])

    def same(a, b):
        """Same screen, and not pointing at two different things on it."""
        if "draw" in (a["kind"], b["kind"]) or not same_screen(sig_of(a), sig_of(b)):
            return False  # marks drawn on screen: too thin to tell apart on a thumbnail, never merged
        if a["kind"] not in UNPOINTED and b["kind"] not in UNPOINTED:  # two pointing moments: where matters
            pa, pb = where(a), where(b)
            if pa and pb and np.hypot(pa[0] - pb[0], pa[1] - pb[1]) > SAME_SPOT:
                return False
        return True
    attach = pick_spread(stars, max_images, same) if max_images else []
    for i, a in enumerate(attach, start=1):
        a["attached"] = i
        a["window"] = window_at(windows, a["t"])
        try:  # the image's number in its corner, so a chat that reorders attachments can't mix them up
            path = os.path.join(out_dir, a["star"])
            stamp(Image.open(path).convert("RGB"), "%d · %s" % (i, fmt(a["t"]))).save(path, quality=82)
        except OSError:
            pass
    for a in stars:  # a starred frame left out because it shows the same screen as an attached one
        if not a.get("attached"):
            twin = next((b for b in attach if same(a, b)), None)
            if twin is not None:
                a["same_as"] = twin["attached"]

    when = meta["started_at"].replace("T", " ")[:16]
    video = os.path.join(rec, "preview.mp4")
    review = os.path.join(rec, "review.md")
    text = paste_text(entries, when, duration, len(attach), len(stars), review, video, windows)
    md = review_text(rec, entries, when, duration, len(flat), model_used, meta, video, frame_cmd)
    with open(review, "w", encoding="utf-8") as fh:
        fh.write(md)
    with open(os.path.join(rec, "recording.md"), "w", encoding="utf-8") as fh:  # the old name, for tools that look for it
        fh.write(md)
    for name in ("message.txt", "notes.txt"):
        with open(os.path.join(rec, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    images = [os.path.join(out_dir, a["star"]) for a in attach]
    files = [os.path.join(rec, "notes.txt")] + images
    with open(os.path.join(rec, "paste.json"), "w", encoding="utf-8") as fh:
        json.dump({"files": [os.path.relpath(p, rec) for p in files], "notes": len(entries),
                   "frames": len(flat)}, fh, indent=1)
    return {"text": text, "images": images, "files": files, "notes": len(entries), "frames": len(flat)}


def silent_text(en, windows):
    n = sum(1 for a in en["anchors"] if a["kind"] == "click")
    bits = ["%d click%s" % (n, "" if n == 1 else "s")] if n else []
    went = [w for w in windows if en["lo"] <= w["t"] < en["hi"]]
    if went:
        bits.append('switched to "%s"' % page_key(went[-1]["title"])[:80])
    return "(no talking%s)" % (": " + "; ".join(bits) if bits else "")


BROWSER = re.compile(r"\s[-–—]\s(Google Chrome|Microsoft​? Edge|Mozilla Firefox|Brave|Opera|Safari|Arc)$")


def window_at(windows, t):
    """The window title in front at t (the last change at or before it)."""
    title = None
    for w in windows:
        if w["t"] > t + 0.3:
            break
        title = w["title"]
    return title


def short_title(title):
    t = BROWSER.sub("", page_key(title))
    return t if len(t) <= 60 else t[:57].rstrip() + "..."


def caption(a):
    """What an attached image shows, for its note's line: number, time, why it was picked, the page."""
    why = {"word": "where I said %s" % a.get("label", ""), "page": "the page that opened",
           "opened": "the page that opened", "draw": "the marks I drew", "rest": "where my cursor stopped",
           "click": "the back/forward button" if a.get("nav") else "my click",
           "mid": "what was on screen"}.get(a["kind"])
    n = a.get("attached")
    bits = ["image %d" % n if type(n) is int else "image", fmt(a["t"])] + ([why] if why else [])
    if a.get("window") and short_title(a["window"]):
        bits.append("on \"%s\"" % short_title(a["window"]))
    return "[%s]" % " · ".join(bits)


def paste_text(entries, when, duration, n_attached, n_stars, review, video, windows):
    lines = [
        "Screen recording, %s, %s long. I talked through what I want while pointing and clicking on my screen."
        % (when, fmt(duration)),
    ]
    if n_attached:
        drew = any(a["kind"] == "draw" and a.get("attached") for en in entries for a in en["anchors"])
        lines.append(("The attached image is the key moment, stamped with its time in the corner. " if n_attached == 1 else
                      "The %d attached images are the key moments, numbered in the order they happened; each one's "
                      "number and time are in its top-left corner and the note it goes with names it. " % n_attached)
                     + "Red ring = a click, yellow ring = my cursor, orange line = where my cursor just moved. "
                     + ("Lime marks = what I drew on screen to point things out. " if drew else "") +
                     "\"This\" or \"here\" means where my cursor is. Read every note, then look at its image.")
    lines.append("")
    for en in entries:
        refs = [caption(a) for a in en["anchors"] if a.get("attached")]
        named = {a["attached"] for a in en["anchors"] if a.get("attached")}
        for a in en["anchors"]:
            if a.get("same_as") and a["same_as"] not in named:
                refs.append("[same screen as image %d]" % a["same_as"])
                named.add(a["same_as"])
        tail = ("  " + " ".join(refs)) if refs else ""
        if en["kind"] == "note":
            lines.append("[%s] %s%s" % (fmt(en["note"]["start"]), en["note"]["text"], tail))
        else:
            lines.append("[%s] %s%s" % (fmt(en["lo"]), silent_text(en, windows), tail))
    lines += ["", "If you can open files on my computer, every frame (with close-ups) is listed in %s and the "
              "video is %s." % (review, video)]
    if n_stars > n_attached:
        lines[-1] += " %d more starred frames are there." % (n_stars - n_attached)
    return "\n".join(lines) + "\n"


def review_text(rec, entries, when, duration, n_frames, model_used, meta, video, frame_cmd):
    n_notes = sum(1 for e in entries if e["kind"] == "note")
    lines = [
        "# Lookhere recording · %s · %d notes · %d frames" % (fmt(duration), n_notes, n_frames),
        "",
        "Recorded %s. The user clicked through something on screen and talked about it, mostly what they "
        "want. Work as if you sat next to them:" % when,
        "- Notes are in the order they were said. Read the words first; the frames under each note show what "
        "was on screen then, and \"this\"/\"here\" means where the cursor is in them.",
        "- Frame paths are relative to `%s`." % rec,
        "- `_full.jpg` = the whole monitor (long edge 1568 px). `_zoom.jpg` = 960x540 close-up around the cursor "
        "at full resolution, for reading small UI. The time is stamped in the top-left corner.",
        "- Marks: yellow ring = cursor, orange line = cursor path over the 2 s before, red ring with ticks = click, "
        "lime strokes = marks they drew.",
        "- ★ = the one image to look at for that note (up to %d of them were also pasted into the chat); open its "
        "`_zoom.jpg` when you need to read small text." % PASTE_IMAGES,
        "- Times are m:ss from the start, with pauses cut out.",
        "- Voice: %s. Mic: %s." % (model_used, meta.get("mic", "?")),
        "- The screen video with the voice: `%s` (written a few seconds after the paste)." % video,
    ]
    if frame_cmd:
        lines.append("- Any other moment: `%s` writes its frame and close-up into frames/ and prints their paths."
                     % frame_cmd)
    lines += ["", "## Notes", ""]
    for en in entries:
        if en["kind"] == "note":
            n = en["note"]
            lines.append("### [%s–%s] %s" % (fmt(n["start"]), fmt(n["end"]), n["text"]))
        else:
            lines.append("### [%s–%s] (no talking)" % (fmt(en["lo"]), fmt(min(en["hi"], duration))))
        for a in en["anchors"]:
            if not a.get("files"):
                continue
            full, zoom = a["files"]
            star = a.get("star")
            pasted = " (pasted as image %d)" % a["attached"] if type(a.get("attached")) is int else ""
            lines.append("- %s %s: %s`frames/%s` · %s`frames/%s`%s" % (
                fmt(a["t"]), a["label"], "★ " if star == full else "", full, "★ " if star == zoom else "", zoom, pasted))
        lines.append("")
    return "\n".join(lines)


def extra_frame(rec, t_label):
    """`--frame <m:ss>`: the frame and close-up of any moment, written into frames/. Returns the paths."""
    import process
    with open(os.path.join(rec, "events.json"), encoding="utf-8") as fh:
        raw = json.load(fh)
    try:
        with open(os.path.join(rec, "edits.json"), encoding="utf-8") as fh:
            edits = json.load(fh)
    except (OSError, ValueError):
        edits = {}
    kept = process.kept_intervals(raw, edits)
    meta, _ = process.apply_cuts(raw, None, kept)
    t = parse_time(t_label)
    if not 0 <= t <= meta["duration"] + 0.5:
        raise ValueError("%s is outside the recording (0:00 to %s)" % (t_label, fmt(meta["duration"])))
    out_dir = os.path.join(rec, "frames")
    os.makedirs(out_dir, exist_ok=True)
    click = next((c for c in meta["clicks"] if abs(c["t"] - t) < 0.3), None)
    anchor = {"t": t, "kind": "click" if click else "mid", "click": click}
    src = Sources(rec, meta, raw, kept, paths.ffmpeg_exe())
    src.raw_near = 0.2
    tag = "extra_%s" % fmt(t).replace(":", "m") + "s"
    names = render(src, anchor, 0, out_dir, meta.get("track", []), meta["monitors"])
    if not names:
        return []
    out = []
    for old, suffix in zip(names, ("_full.jpg", "_zoom.jpg")):
        dst = os.path.join(out_dir, tag + suffix)
        os.replace(os.path.join(out_dir, old), dst)
        out.append(dst)
    return out
