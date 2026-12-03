# Long recordings: transcription in pieces (2026-12-04)

Branch `burn/make-it-better-2026-12-04`, off `burn/review-fixes-2026-12-04` (04df8b6). Local only, nothing pushed.

## The problem
The speech model builds its features for the whole voice track at once: about 50 MB per minute of
speech on large-v3-turbo, so roughly 9 GB for 3 hours of talking (a MemoryError left the paste with
frames and no transcript). small.en on the CPU grew about 28 MB per minute.

## What changed
- `process.transcribe` now feeds the model **pieces of about 5 minutes** (`CHUNK_SECONDS = 300`) and
  joins the words, with each piece's times moved back into the recording's own timeline. A track under
  7.5 minutes is still **one piece, exactly as before** (all 15 saved recordings give the same word list,
  text and times, as the old code).
- **Cuts go in pauses** (`chunk_plan`): near each 5 minutes (+-60 s) it picks the longest quiet stretch
  (20 ms frames under 1.5x the window's 20th-percentile level, never above a quarter of its 90th
  percentile; at least 0.2 s) and cuts in its middle. Why: the model already read 30 s windows with
  `condition_on_previous_text=False`, so a cut in a pause removes nothing it could have used, no word can
  be split, and the pieces simply join end to end: nothing to de-duplicate.
- **Fallback if there is no pause** (continuous talk or noise for a whole 2-minute search window): the two
  pieces overlap by 10 s and `_join` puts the seam in the longest stretch free of words in *both*
  transcripts, keeping the first piece's words before it and the second's after. No word is cut in two,
  but where the two transcripts disagree about the overlap itself a filler or a word can be lost or doubled:
  forcing an overlap cut every 45 s through the 11 min joined track (14 seams, a test case; real tracks
  only get this with no 0.2 s pause in a 2-minute window) differed from one pass by 10 words only-before and
  4 only-after within +-5 s of the seams (mostly "um", "like"), 96.5% of words identical overall. Picking
  the gap closest to the cut instead of the longest was tried and made no difference, so it was left out.
  (The independent review found the same, about one word per such seam.)
- The slower model of the CPU/GPU race now **stops after its current piece** once the other has won (it
  used to run on for the whole recording in the background).
- `apply_cuts` no longer copies the 16 kHz audio when nothing was cut (one fewer 0.7 GB copy for 3 h).
- Same code path for the Mac GPU model (`speech_mlx`): untested here (Windows PC only); it is called once
  per piece, and its own voice-activity check and 30 s windows run per piece. Per CLAUDE.md the Mac path
  needs a MacBook test before release.

A bug the new unit tests caught on the way: with a window of unbroken speech the "quiet" level rose to
speech level and the whole window counted as quiet, putting a cut mid-word. Fixed (quiet is capped at a
quarter of the window's loud level).

## Numbers (this PC: RTX 3080, 64 GB RAM; large-v3-turbo on the GPU; small.en on the CPU)
Memory = growth of the process's working set while transcribing, sampled every 20 ms (the model-load
spike of ~1.9 GB is separate and the same before and after).

| track | model | before: memory growth / time | after: memory growth / time |
|---|---|---|---|
| 3 h (the 11 min of saved recordings x16) | large, GPU | **6986 MB** (peak 7.9 GB) / 205 s | **816 MB** (peak 1.75 GB) / 160 s, 39 pieces |
| 34 min (x3) | small, CPU | 1321 MB / 216 s | 664 MB / 221 s, 7 pieces |
| 11.3 min (all 15 recordings joined) | large, GPU | 607 MB / 12.4-13.0 s | 771 MB / 12.1 s (2 pieces) |
| 11.3 min | small, CPU | 674 MB / 94 s | 666 MB / 105 s (2 pieces; 90 s with 2-min pieces) |
| each saved recording (0.05-3.8 min) | large | 23-584 MB | identical (one piece) |

Memory is now flat with length (committed memory of the whole process is 1.2-1.4 GB; about 550 MB working-set growth is the floor for any speech with the large model, plus
~250 MB for one piece of features). Time is the same or better (3 h: -22%).

## Transcript quality, before vs after (word-level diff, `tools/review/compare_words.py`)
- **All 15 saved recordings, default settings:** identical word lists (text and times), both models.
- **3 h synthetic (default 5-min pieces):** 13029 of 13313 words identical (97.9%); 284 only before, 243
  only after; matched words' start times: median 0.01 s apart, 1.8% moved by more than 1 s (Whisper
  stretches a word's start over the pause before it, and where it does depends on where its window
  starts). 38 seams, 0 overlap seams. No word doubled at a seam (adjacent same-word pairs 8 before, 9
  after), no time going backwards. Around the 38 cuts (+-3 s) the new transcript has more words (110 vs 72):
  the whole-track pass had dropped a spoken stretch ("Like that sort of stuff.") that the fresh window
  after the cut caught. Differences elsewhere are fillers (um, like) and low-confidence passages whose
  window moved.
- **11 min joined, large:** 1 cut (default) 98.8%; 5 cuts (2-min pieces) 96.4%; 10 cuts (1-min pieces) 95.3%.
  **34 min small:** 98.0%.
- **Seams made on purpose, every saved recording cut into ~20 s pieces (4-10 cuts each):** 99.0% of words
  identical; around the cuts +-3 s: 6 words differ before / 12 after across 23 cuts; no doubled words.
- Unit tests (`SpeechInPieces`, 10 tests + a 40-case fuzz run by hand): with a stand-in model that hears a
  word at every loud burst, the joined words equal one pass exactly (to 1 ms), for pauses, for unbroken
  runs (overlap fallback), for mixes, silent tracks, a failing piece (whole pass fails, as before) and
  cancel.

## Kit
`tools/review/check.py`: 13 checks, PASS (compile, 37 unit tests, 8 smoke rebuilds, source recording
untouched, and new step 4: the real speech model on the reference recording in ~20 s pieces gives 98.9% of
the words of one pass; a 30 min track grows memory 805 MB). New helpers: `speech_bench.py`,
`compare_words.py` (README updated).

## Not done / limits
- 3 h of CPU small.en not run (about 20 min); its projection from 11 -> 34 min is ~5 GB before, flat now.
- Mac GPU path: untested (see above). The `.exe` build was not rebuilt or installed.
- The audio array itself (16 kHz mono, 0.7 GB for 3 h) still lives in memory, as before.
- Whisper's word times can differ by seconds around long pauses between a whole-track pass and pieces
  (neither is "right"); notes.py anchors frames to them, so a frame choice can differ on pieced runs.
