# Lookhere review kit

For the independent reviewer that checks Lookhere before Morgan sees it. Use these, add to them.

## Safety rules (always)
- Morgan's own Lookhere may be RUNNING from this folder (pythonw screen_explain.py). Never stop,
  restart or kill it. Never edit `config.json` or anything under `recordings\` except your own test
  recordings (delete them after).
- Never modify a real recording. Work on COPIES in your scratch folder (`rebuild.py` does this).
  Reference case: `recordings\2026-11-13_135649` (3:46, library-embosser designs). Hash it before and
  after: `cd <rec> && find . -type f -exec sha1sum {} + | sort -k2 | sha1sum` (was bc6ad9e0... on 30 Nov 2026).
- No mouse, keys or injected input; don't control his apps or browser. Clipboard only if you save and
  restore its text around the test.
- No commits, pushes or releases. Read-only on the code except this kit.
- `venv\Scripts\python.exe screen_explain.py --selftest` is safe (records 5 s silently, builds, deletes
  its folder; rewrites selftest.json).
- Run Python with `-I` and `PYTHONIOENCODING=utf-8`.

## Helpers
- `rebuild.py <recording> <scratch_dir> [variants] [--video]`: copies a recording (minus its outputs),
  applies edge-case variants (`nomic noclicks novideo onemon trim pauses dropraw`), runs process.py
  and prints the paste (message.txt), the attached files and result.json timings.
- Pull any moment from a copy: `venv\Scripts\python.exe -I process.py <copy> --frame M:SS`
  (exit 2 = bad or out-of-range time).

## Reference-case ground truth (what each design's attached image should show)
1. oval Amit Bukshpan lily-of-the-valley pin (0:18-0:20); blue "birds white background" pin (0:33-0:40);
   embossed sparrows (0:47)
2. floral scalloped/crimped border (1:00-1:11); teal "sirena" mermaid (1:25)
3. Lorena Grundy circle (1:56, its pin page opens 2:02-2:17); Sign & Seal Charles Design cursive TS
   (page open 2:31-2:37)
4. love noe hand-drawn S G V ovals (click at 2:50.8, pin page loads ~2:52)

## Findings log
- 2026-11-30 (0.4.0 review): word-anchored stars use the 960x540 close-up, which misses the pin when
  the cursor rests beside it (design 4 close-up = grey loading placeholders from a raw frame 0.6 s
  after the click). Silent + no-click takes over 30 s produce an empty paste. dropraw crashes the build.
- 2026-11-30 (0.4.0 re-check): attachments are now full frames. Design 4 fixed (2:51 love noe page
  loaded). Still missing: design 3 cursive TS (attached 2:28 = Rose Design page with a nav menu open;
  the Charles Design TS shows at 2:32-2:34, not attached); design 2 border and design 3 Lorena only as
  ringed board thumbnails at the click (1:11, 2:01), not the opened pin pages (1:12, 2:03). 0:48 image
  is a board shot; the embossed sparrows land on the 1:02 image under design 2's note.
  nomic+noclicks now 8 images (one per 30 s). dropraw: no crash but 0 images and, with --video, no
  preview.mp4 although the paste text points at it. Tip: `process.py <copy> --frame M:SS` is quick
  for checking what was on screen between attached moments.
- 2026-11-30 (0.4.0 re-check 2): all four designs now in the 9 images (0:20/0:39/0:53 design 1, 1:12 border
  pin page + 1:29 sirena design 2, 2:03 Lorena pin page + 2:34 Charles Design TS design 3, 2:51 love noe).
  Leftovers: 1:02 slot is a second sparrows shot under design 2's note; a click-opened star can fall past
  its note's end (2:34 sits on the [2:18] note and is listed out of order in review.md before 2:30); two
  notes can star the same moment (0:53 twice, one attached). Variants all exit 0. Selftest must run
  WITHOUT -I (with -I it can't import paths).
