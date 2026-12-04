# Make it better, second pass: what lands in the chat (2026-12-04)

Branch `burn/make-it-better-2-2026-12-04`, off `burn/make-it-better-2026-12-04` (274e0bc). Local only, nothing pushed.
Every number below comes from saved recordings rebuilt as copies (`tools/review/rebuild.py`); nothing recorded
the screen or mic, nothing touched the clipboard. A person's name in the sample paste is replaced by `[name]`.

## What changed

1. **Notes end where a thought ends** (`notes.group_notes`). A pause of 1-2.5 s no longer splits a note in
   mid-sentence (it still does after a comma or full stop, after 2.5 s, or once the note is 15 s+). A page
   change splits only at a clause end. A note that hits the 25 s cap splits at its last sentence end, else its
   longest pause, else its last comma (it used to cut wherever 25 s fell).
2. **Cleaner text** (`notes.clean_text`): "um", "uh", "erm" and stutters of words never doubled on purpose
   ("the the", "I I"; not "that that", "had had", "no no") are dropped from the pasted text, and a note that starts a sentence starts with a capital. The word list and its times are
   untouched (frames still anchor to every word); transcript.txt is unchanged.
3. **Screenshots of pages that have finished drawing** (`notes.settle`). A "page that opened" moment used to be
   taken 1 s after the page changed, often with grey placeholder boxes. It now moves to the first frame on the
   same page, before the next click and within 4 s, that has 90% of the detail the page reached (detail =
   the captured frame's JPEG size). Pointing moments ("this", clicks) are not moved.
4. **No two pasted images of the same screen** (`notes.pick_spread(..., same)`, `signature`, `same_screen`).
   A starred frame that shows the same screen as one already chosen (96x54 grey thumbnail, mean difference
   under 4/255) is skipped; its note says `[same screen as image N]`, and the slot goes to a different
   screen. Never merged: two pointing moments ("this", clicks, cursor stops) whose cursors are over 200 px
   apart, and frames with marks drawn on screen (too thin to tell apart on a thumbnail).
   **A note that clicks through to another screen gets that screen too** (a second star, ranked just below
   its main one): a longer note can say "like this one ... but with a floral border" and then open the border.
5. **Numbered, captioned images.** Each attached image has its number and time in its corner ("3 · 0:56"), and
   its note line says what it is: `[image 3 · 0:56 · the page that opened · on "Pin on Library embosser"]`.
   A chat that reorders attachments can't mix them up, and the AI knows why each picture is there and which
   page it shows. review.md marks each frame that was pasted ("pasted as image 3").
6. **Settings: "Screenshots in each paste"** (Notes only / 4 / 9 / 15). It was a config.json-only setting.
   New `screen_explain.paste_images()` reads it safely (bad values fall back to 9).

## Before / after, all 15 saved recordings (same code path, `old_app.py 274e0bc` vs this branch)

All 30 rebuilds exit 0.

| | before | after |
|---|---|---|
| notes | 61 | 54 |
| notes ending mid-sentence | **27** | **11** |
| pasted image pairs showing the same screen | **11** | **1** (the pencil test: two sets of drawn marks, kept on purpose) |
| "um/uh" left in the pasted text | 3 | 0 |
| images attached | 45 | 38 (duplicates dropped; each such note names its twin) |
| note lines that point at an image | 45 | 46 |

Per recording (notes / mid-sentence / images / duplicate pairs): 110846 5/3/5/4 -> 4/1/2/0; 111542 3/2/3/3 ->
3/2/1/0; 135649 (reference) 21/11/9/1 -> 19/4/9/0; 111015 13/8/9/2 -> 10/3/8/0; 203304 8/2/8/0 -> 7/1/7/0;
201347 2/0/2/1 -> 2/0/2/1; the nine one-note recordings are unchanged. The kit's five pencil cases
(`draw_cases.py`) attach exactly the same frames as before.

### The reference recording's paste (2026-11-13_135649, 3:46)

Before (excerpt):
```
[0:02] Okay, here is what I want for the library embosser. I want an oval shape
[0:18] like this one with the words from the library of and two dots and then under here the name will be [name]. For  [image 0:20]
[0:32] the design, I want two birds. We're going to use these, but they can't be so detailed. They need to be like flat,  [image 0:39]
[0:47] like these birds.  [image 0:53]
[0:53] See how it's like less detail? That's how the embossing works. That's design one.
[1:00] Second design will be this same oval  [image 1:02]
[1:10] shape, but we're going with like a floral sort of crimped exterior line.  [image 1:12]
[1:21] On the inside will be, the
[1:25] inside design will be this mermaid but without the lines. So this whole figure but like filled in,  [image 1:29]
[1:40] not line shaded. And then again, same words
[1:46] on the outside. Third design will be
[3:37] Um, has to be SVG, has to be black and white. So yeah, let's plan that out.
```
After:
```
[0:02] Okay, here is what I want for the library embosser. I want an oval shape
[0:18] like this one with the words from the library of and two dots and then under here the name will be [name]. For the design, I want two birds.  [image 1 · 0:20 · where I said "this" · on "Pin on Library embosser"] [image 2 · 0:34 · the page that opened · on "Pinterest"]
[0:37] We're going to use these, but they can't be so detailed. They need to be like flat,  [image 3 · 0:39 · where I said "these" · on "birds white background."]
[0:47] like these birds.  [image 4 · 0:56 · the page that opened · on "Pin on Library embosser"]
[0:53] See how it's like less detail? That's how the embossing works. That's design one.  [same screen as image 4]
[1:00] Second design will be this same oval shape, but we're going with like a floral sort of crimped exterior line.  [image 5 · 1:14 · the page that opened · on "Pin on Library embosser"] [same screen as image 4]
[1:21] On the inside will be, the inside design will be this mermaid but without the lines.  [same screen as image 6]
[1:35] So this whole figure but like filled in, not line shaded.  [image 6 · 1:36 · where I said "this" · on "Pin on Library embosser"]
[1:43] And then again, same words on the outside. Third design will be
[3:37] Has to be SVG, has to be black and white. So yeah, let's plan that out.  [same screen as image 2]
```
Settling, seen on the frames (not committed: they show the recorder's own browser): the 0:53 "page that opened"
frame was a pin with a column of grey placeholders; it is now 0:56 with the related pins drawn. Same at 2:03 -> 2:05.

### Settings window
Pictures made with the new `tools/review/ui_shot.py` (window drawn by PrintWindow while fully transparent:
no screen capture; mic names and folder are generic stand-ins).

Before: ![before](img/settings-before.png)
After, dark: ![after dark](img/settings-after-dark.png) After, light, "Notes only" chosen: ![after light](img/settings-after-light.png)

## Independent review
- Round 1: **FAIL**, 2 major. (1) Design 2's floral border page (1:12) was attached nowhere: the merged note
  kept one image, the 1:02 "this" on the sparrows page. Fixed: the second star above; it is now image 5 (1:14).
  (2) In two pencil cases the later drawn marks were dropped as "same screen". Fixed: drawn-marks frames are
  never merged. Minors fixed: stutter removal limited to words never doubled on purpose; a note that was only
  "um." keeps its text; a "meanwhile" image's caption says "what was on screen". Minor left: on 111015 the 1:14
  moment pointing at the frame is "[same screen as image 1]" (0:20, the page as it opened).
  Reviewer's kit additions kept: `fixed_words.py` (old vs new with one saved transcript), `draw_cases.py` from a worktree.

## Tests and kit
- New unit tests: `CleanerNotes` (7, incl. meant repeats), `SmarterPicks` (8), `PasteImagesSetting` (2); one old expectation
  updated (a one-word note is now "Hello", capitalised).
- `tools/review/ui_shot.py` and README notes on the paste checks.

## Not done / limits
- No review/trim step before the paste: History already has Trim (after the paste); a pre-paste editor is a
  bigger UI change and was left for a decision.
- "Detail" for settling is the JPEG size: a page that gets simpler as it loads (a spinner replaced by white)
  would keep its first frame, as before.
- A note can still end mid-sentence when the speaker pauses 2.5 s+ (11 left across all recordings).
- Whisper's own oddities stay ("Then And we'll try..."). Mac path: same code, not run on a Mac.

## Re-check after the fixes: **PASS**
Fresh reviewer: both majors fixed (design 2 border = image 5 at 1:14; all 5 pencil cases attach the same frames as
before), kit 13/13, recording hashes unchanged. Known minor/cosmetic: a different transcript of the same recording
can still split a note mid-sentence at a long pause; "so so good" becomes "So good"; a note after a mid-sentence
split starts lower-case. Unverified: the Settings row clicked in the running app, the Mac path, a real paste.
