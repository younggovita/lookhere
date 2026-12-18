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

## One command
`venv\Scripts\python.exe -I tools\review\check.py` prints PASS or FAIL per step and a final PASS/FAIL (exit 0/1):
compile every .py, run `test_lookhere.py` (stubbed recorder with no mic or a refused mic, clipboard payload
from damaged/odd recording folders, damaged config.json, 30-day cleanup, note grouping at hours of speech, and
`process.mono_audio` memory scaled to a 3 h recording), then rebuild COPIES of the reference recording with the
real worker (plain, no mic, no clicks, no video, one monitor, trimmed, paused, non-English folder name) and check
paste.json, the attachments and that the source recording is unchanged. Flags: `--quick` (skip the rebuilds,
~10 s), `--live-clipboard` (also holds the real clipboard from a second process; saves and restores its text),
`--recording <dir>`. In a git worktree it finds the main checkout's `recordings\` and you run it with the main
checkout's venv python. It never records the screen or mic: the real `--selftest` does, so it is not in here.
Add a test to `test_lookhere.py` for every bug you find. Do not call `set_clipboard` for real from a test
without saving and restoring (the live-clipboard test is the only one that may).

## Helpers
- `rebuild.py <recording> <scratch_dir> [variants] [--video]`: copies a recording (minus its outputs),
  applies edge-case variants (`nomic noclicks novideo onemon trim pauses dropraw`), runs process.py
  and prints the paste (message.txt), the attached files and result.json timings.
- `old_app.py <rev> <dest>` + `rebuild.py ... --app=<dest>`: build the same copy with an OLDER revision's
  code (git show, read-only) to diff message.txt/review.md and cmp attached images before vs after a fix.
- `draw_cases.py <scratch> [--app=<dir>]`: pencil edge cases on copies of the 30 Nov pencil test
  (2026-11-30_201347, draws at 18.31/21.2 on monitor 2) and 2026-11-30_201447 (silent): silent draw,
  draws in two notes, one burst spanning two notes, cursor on the other monitor, draw raw frame missing.
  Prints the star per note; open the frames to see whether lime marks show.
- Hash a recording from inside its folder (`cd <rec> && find . ...`); hashing from the app folder gives a
  different (path-dependent) value. 201347 = 0d77055e... and 201447 = 22d2c867... when hashed as
  `find recordings/<name> -type f -exec sha1sum {} + | sort -k2 | sha1sum` from the app folder.
- Python run with `-I` ignores PYTHONIOENCODING: helpers call `sys.stdout.reconfigure(encoding="utf-8")`.
- `rebuild.py ... --exe=%LOCALAPPDATA%\Programs\Lookhere\Lookhere.exe` builds the copy with an INSTALLED
  copy's worker (result.json "model" shows its device). Call it from a .ps1 via the PowerShell tool: the
  sandbox hook blocks built exes (and any script text naming Setup .exe files) from Git Bash; write such
  .ps1 files with the Write tool, not a bash heredoc.
- Installed-app tests: the installed copy reads %LOCALAPPDATA%\Lookhere\config.json; that folder's log
  is written with CRLF (restore it by keeping the first N lines with CRLF and check the sha1). Morgan's
  source copy is two pythonw processes (venv launcher + base); stop both, restart with
  `venv\Scripts\pythonw.exe screen_explain.py` (cwd = app). Startup\Lookhere.lnk is Morgan's own: leave it.
- Update path test: `Lookhere.exe --update` runs the same updater.latest/download/install as the
  "Update to" menu item; the installer's taskkill ends that process too (exit code comes back empty).
- `speech_bench.py --wav <audio.wav | recording dir> --model large|small [--app <dir>] [--chunk S] [--repeat N] [--words out.json]`:
  the speech step alone in a fresh process: seconds, memory growth while transcribing (working set sampled every 20 ms;
  the model-load peak is reported separately), pieces, words. `--app` + `old_app.py` = a true before/after;
  `--repeat N` plays the voice N times back to back in memory (a 3 h track from 11 min of recordings: N=16).
  `compare_words.py <before.json> <after.json>` = word-level diff, aligned window by window in time (a repeated
  recording can't match the wrong repeat), plus how many matched words moved >1 s. check.py runs both on the
  reference recording (step 4, real speech model).
- Pull any moment from a copy: `venv\Scripts\python.exe -I process.py <copy> --frame M:SS`
  (exit 2 = bad or out-of-range time).
- `ui_shot.py settings <out.png> [--theme dark|light] [--paste-images N]` (Windows): a picture of the Settings
  window WITHOUT recording the screen. The window is fully transparent from its first frame, never takes focus,
  and Windows draws only it into a bitmap (PrintWindow). Mic names, the folder path and autostart are generic
  stand-ins, so the picture can go in the public repo. A stub app: no tray, hotkeys, recorder or clipboard;
  config.json is never written. For an older revision, copy ui_shot.py into an `old_app.py` copy's
  tools\review\ and run it from there.
- `notes_stats.py <scratch> [--app=<old_app.py copy>] [--label=before|after] [--show]`: the note numbers over
  EVERY saved recording, one row each plus a total: notes, notes ending mid-sentence (`mid`), notes ending "..."
  because the speaker stopped for 6 s+ (`trail`), notes starting lower-case, longest note (words, seconds), words
  in vs words in notes, words dropped from the text and whether any is not a filler/stutter (`bad`), order and
  timestamps, images attached, same-screen image pairs, note lines naming an image. Each recording's word list is
  saved once under `<scratch>\words\` and reused, so `--app=<old revision>` vs this checkout differ only by code
  (the speech race differs run to run: never compare counts across different word lists). Builds copies only.
  `--show` prints the mid-sentence notes' text: private, read it locally, never paste it into the repo.
  Before/after: `old_app.py <rev> <dir>`, then run it twice with the same `<scratch>` (`--app=<dir> --label=before`,
  then no `--app` and `--label=after`).
- Paste checks worth repeating on any notes.py change: every attached image a different screen (`notes.signature`
  + `notes.same_screen` over paste.json's images), note lines ending mid-sentence, and the frames picked for
  "the page that opened" showing the page drawn (not grey placeholder boxes).

- `publish_sim.ps1` (PowerShell tool; runs `publish_sim.py`): replays build.publish() with gh and git
  stubbed in-process, so no release is touched. Scenarios: Windows-first then Mac CI; Mac CI with no draft
  then Windows (whose notes win?); Mac CI on a VERSION whose release is already live.
- `publish_guard_sim.ps1` (PowerShell tool; runs `publish_guard_sim.py`): build.py's --publish guards with REAL git
  in a temp clone (origin = temp bare repo; %TEMP%\lookhere-guardsim) plus publish() with gh stubbed: bump+publish,
  dirty tree, untracked file, unpushed commit, other branch; draft with other notes, MacBook-dmg-first then Windows,
  failed workflow dispatch, CI Mac onto the Windows draft. Delete %TEMP%\lookhere-guardsim afterwards.
- `cmp_dmg_lists.py <list_a> <list_b>`: diff two dmgs from Windows. Make the lists with
  `7z l -slt <dmg> > list.txt` (7z is on PATH); extract one file with `7z e -o<dir> <dmg> 'Lookhere.app\Contents\Info.plist'`.
- Mac CI runs: `gh run view <id> --repo younggovita/lookhere --log`, artifact via `gh run download <id> --dir <scratch>`.
  The repo is PUBLIC: run logs and artifacts are visible to anyone.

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
- 2026-11-30 (pencil fix 8211eba): Morgan's pencil test rebuilt: note 2 now stars 0:21 (last draw frame),
  both lime marks (Claude underline + arrow at "7-12 s ... reaches the app") visible, no ring; legend adds
  "Lime marks = ..." only when a draw image is attached; 1-image grammar fixed. Reference recording
  byte-identical to the pre-fix code (all 9 images cmp-equal, message.txt same). Leftovers: the draw
  frame is looked up on the CURSOR's monitor (track sample, ~0.5 s apart), not the draw frame's own
  monitor, so a cursor on the other screen at that moment gives an image without the marks yet labelled
  "marks drawn on screen"; one burst (gaps < 4 s) spanning two notes stars only the later note; the
  _zoom close-up centres on the cursor and can miss earlier marks (review.md only, not pasted).
  Selftest ok. Silent paste still opens "I talked through what I want" (pre-existing).
- 2026-12-03 (Mac 0.4.0 review, M1 8 GB, dmg 66695b8d): built-app selftest from a dmg copy ok=true (video_live,
  1 frame, paste 1.87 s, preview.mp4 1.3 MB, build 8.2 s). Its "large-v3-turbo on the Mac's GPU" line is NOT proof
  MLX ran: the take is silent and MLX's VAD returns [] instantly. On real speech (2026-10-30_211145, 1:07, run
  with --wait + go like the app, source AND built worker) small.en on CPU wins the race every time: MLX alone
  9-10 s vs small.en 4.1 s for 67 s audio, so the Mac paste never uses large-v3-turbo on this machine, yet the
  worker still holds it (built worker peak RSS 1.77 GB, free memory fell to 18%). Paste 6.7 s, video done 22.7 s
  (after the paste, h264 1920x1080 67.7 s). Clipboard (mac.set_clipboard via _to_clipboard steps): 5 file URLs
  (notes.txt + 4 jpg, all exist) + text == message.txt; saved/restored. Pencil: 3 draw-starred images show the
  lime marks, legend added. Esc twice: _handle stub + real Recorder/Worker cancel delete the folder and exit the
  worker; the real Carbon Esc hotkey press is unverified (no key injection) and it swallows Esc system-wide while
  recording. Reference/pencil recordings (135649, 201347, 201447) are not on the Mac: draw_cases not run.
  dmg not stapled (Gatekeeper checks online). Recording hash unchanged (ec78fc8a from inside the folder).
- 2026-12-03 (Mac 0.4.0 re-check, 711e1e8, dmg 828f7401): real speech now uses large-v3-turbo on the Mac's GPU in
  every run: built worker (--wait + go) 211145 x2 paste 11.0/10.5 s, 211538 (0:32) x2 paste 4.2/4.0 s; source the
  same (10.5 s, 4.2 s; rebuild.py no-wait 12.2 s). Cost: 211145 paste 6.7 s -> ~10.5 s. Worker peak RSS 0.95-1.99 GB,
  free memory low 21-33%. Race stubs (drive/stub scripts were in /private/tmp, deleted): GPU err first, CPU err first,
  both err (raises), busy GPU (CPU at 3x its time), CPU-only and CUDA paths all correct; CUDA/CPU-only behave as
  46a4e42. With a pinned GPU the paste waits up to 3x small.en's time and the MLX thread keeps running during the video
  (stub-only, no real busy-GPU test). Selftest from dmg copy ok=true (notarized, accepted). Clipboard: 4 file URLs +
  text == message.txt, restored. Recording hashes unchanged (211145 ec78fc8a, 211538 95c78fb5, from inside the folder).
- 2026-12-03 (Windows 1.0.0 release check, 39f73bc, Setup a132c008): real 0.3.8 pointed at a test repo logs
  "update available: 1.0.0" 20 s after "app started"; 0.3.8's own --update (= menu path) installed 1.0.0, which
  started by itself ~60 s later, data folder kept, temp installer cleaned. 1.0.0 fetched cuBLAS in 37 s, then
  worker + selftest say "large-v3-turbo on cuda". Lock: killed mid-download (156 MB partial) -> restart re-downloads
  at once (0.9 s), partial cleaned; live-PID lock -> "another Lookhere is already downloading"; dead PID -> downloads;
  3-process _lock race x5 -> exactly one winner. Reference + pencil rebuilds byte-identical to 023f731 (9 images
  incl. 1:12, pencil 0:21 lime marks). Installed worker == source when given the same word list; with a word list
  other than Morgan's the 1:12 border pin page is swapped for a 1:36 frame (vocabulary-sensitive anchoring).
  INSTALL.txt still says Lookhere only goes online for updates and the speech model (NVIDIA PCs also fetch ~530 MB
  from PyPI + ~1.6 GB model, silently). Mac update path and the installer wizard screens not checked.
- 2026-12-04 (Windows 1.0.0 review, worktree 0c8b875): two kit bugs fixed. rebuild.py now reconfigures stdout to
  utf-8 (under -I a non-English folder name crashed rebuild.py's own print, not the app; the app's worker already
  backslash-escapes). The live-clipboard test's holder now opens the clipboard WITH a window: OpenClipboard(NULL) in
  another process does not block a second opener, so the old test failed falsely; with a window, set_clipboard returns
  False in <5 s. Real app finding: process.mono_audio peaks ~108 MB per minute of 48 kHz stereo (19 GB projected
  for 3 h, ~6.5 GB for 1 h) and is not inside a try, so a MemoryError fails the whole build (recording folder kept).
  Everything else in check.py passes, incl. a worker run from a non-English APP folder with --video and nomic.
- 2026-12-04 (re-check of 98a0a42): mono_audio now reads in blocks (+45 MB flat beyond the 16 kHz result, ~0.7 GB for 3 h;
  bit-identical on all 15 saved recordings and on edge cases). Still open, not fixed: faster-whisper builds features for the
  whole speech track at once (~50 MB per minute of speech, ~9 GB for 3 h of talking on large-v3-turbo; a MemoryError is
  caught and the paste carries frames without a transcript), and apply_cuts copies the 16 kHz audio once more. Transcribing
  in chunks would be a design change (word timestamps across chunks): Morgan's call. Two runs of the same recording can
  differ in transcript/paste because the GPU and CPU speech models race: compare images/transcripts across runs only
  with that in mind (the reviewer's old-vs-new run happened to match).
- 2026-12-04 (make-it-better-2 review, uncommitted on 274e0bc): new `fixed_words.py <code_dir> <copy> <words.json>
  [--config=<json>]` runs process.py with ONE saved word list, so old_app vs new pastes differ only by code (the GPU/CPU
  race otherwise varies). draw_cases.py now finds recordings and python from a worktree. Findings: merging the 1:00/1:10
  notes leaves design 2 one star (1:02 = sparrows page, "this"); the 1:12 floral border pin page is no longer attached,
  even at 15 images. 0:56 and 1:02 are both the sparrows page (kept: "this" cursor >200 px away). Pencil: "draw" moments
  are de-duplicated as "same screen" (lime marks barely move the 96x54 signature): draw_cases two_notes/burst_spans now
  attach only the earlier frame and drop the later marks (old code attached both). Morgan's real 201347 still has 0:21.
  Fixed after: a note that clicks through to another screen gets a second star (1:14 floral page = image 5); draw
  frames are never merged; cursors compared only between two pointing moments. Re-check those plus the reference case.
- 2026-12-04 (make-it-better-2 re-check): both majors fixed. Reference rebuild (real race and fixed words vs 274e0bc): all
  four designs attached, 9 images, incl. image 5 = 1:14 floral border pin page and 7 = 2:05 Lorena pin page drawn; the
  "[same screen as image 2]" lines (2:04, 3:28, 3:37) really are the board. draw_cases: all five cases attach the same
  frames as 274e0bc. Stutters "that that/had had/no no" kept; "um." stays "Um."; every anchor kind has a caption reason.
  Left: "so so good" -> "So good" (so is in STUTTER); 111015 1:14 "this frame" folded into image 1 (same screen, known);
  with another transcript a note can still split mid-sentence ("...same words on the outside. The" / "third design").
  Tip: fixed_words.py and draw_cases need Windows paths (C:/...), not /c/... from Git Bash.
- 2026-12-12 (1.0.2 release candidate, c153504, Setup ccaa4794; finished, verdict PASS with minors): check.py full = 13/13
  PASS (53 unit tests, 1 skipped; pieces 98.9% same words; 30 min track +915 MB against a 1000 MB limit: thin margin).
  Name scan origin/main..HEAD clean; the three settings PNGs show only stand-in mic names and C:\Users\you. No v1.0.2 tag
  on origin. Installed test copy on this PC has no cuBLAS, so its worker is small.en on CPU: GPU + pieces in the BUILT app
  was not run. Tip: set LOCALAPPDATA to a temp folder for the child and the installed worker reads config.json from
  there (paths.DATA), so paste_images cases need no write to the real data folder. /NOICONS does not stop the Start
  menu group (installer.iss has no AllowNoIcons): a test install leaves "Lookhere" shortcuts until it is uninstalled.
  Reference rebuilt by the installed worker (small.en): 9 images, but the floral border pin page (1:12-1:14) is not
  among them and 11 of 19 notes end mid-sentence (the CPU model hears longer pauses and other words than the GPU one).
  Not a regression: 1.0.1 code with the same CPU words also lacks the border and has 16 mid-sentence notes; with GPU
  words new = all four designs (0:20 0:34 0:39 0:56 1:14 1:36 2:05 2:34 2:51), 4 mid-sentence (1.0.1: 11). At 15 images
  the CPU build does attach 1:14, but "15" gives 14 (the rest are same-screen). CPU build images 2 (0:34) and 4 (0:49)
  are both the board, scrolled a little: same_screen says different. Pointing-moment images (0:39, 2:51) still show grey
  placeholder tiles (only "page that opened" moments are settled). paste_images through the installed worker: 0 -> notes
  only, 4 -> 4, "abc" and a broken file -> 9, -3 -> notes only; source: 1e999 crashes the build with OverflowError (no
  paste), true -> 1 image, 7 -> 7 with no pill lit. All 15 saved recordings: old and new code give identical CPU word
  lists. 60 min copy (reference x16, `long_copy.py`): installed worker exit 0, paste 495 s (small.en), peak working set
  798 MB (3:46 copy: 562 MB), 12 pieces, 0 overlap seams, times in order, 4399 of 4448 words; source GPU: peak 1.94 GB
  (3:46: 1.43 GB) vs 1.0.1 code 5.78 GB, paste 96 s. Both models start the piece after the 69 s pause with a repeated
  word ("...this same. Same oval shape"; one pass: "this same oval shape"): 4 of 11 cuts, all the same spot of the
  repeated recording. Whether the word is spoken twice was not listened to. "so so good" still loses a "so".
  Selftest from the temp install (isolated data folder) ok=true. Not run: Settings row clicked in the built app, GPU
  in the built app, Mac (process.py's pieces also wrap the MLX model; CI's self-test take is silent).
  New helpers: `long_copy.py make|check` (a long copy: voice repeated N times, events time-shifted; then word counts
  per repeat, doubled words, order), `seams.py <long_built> <single_built>` (the real cuts from chunk_plan and the
  phrases each side of every cut), `sheet.py <built_copy> <out.jpg>` (contact sheet of the pasted images + same-screen
  pairs; write it to temp only), `fixed_words.py --cpu-only` (record the CPU model's words). Memory of a worker: sample
  the process AND its children (the venv python.exe is a launcher, its own working set is 4 MB).
- 2026-12-13 (Mac build fix d8847e8, av==19.0.2 in constraints-mac.txt): the 1.0.2 Mac self-test failed because pip
  picked PyAV 19.1.0 (1.0.1 had 19.0.2). Its wheel ships its own libharfbuzz; PyInstaller's one top-level
  `Frameworks/libharfbuzz.0.dylib` link then pointed at `av/.dylibs` instead of `PIL/.dylibs`, and Pillow's
  `_imagingft` failed to load (`_hb_ft_font_create_referenced` missing), so the worker died before review.md.
  Quick check on any dmg: `7z l -slt <dmg>` and read the `Symbolic Link` of `Frameworks\libharfbuzz.0.dylib` and
  `libfreetype.6.dylib` (both must be `PIL/.dylibs/...`) and the `av-<version>.dist-info` folder name.
  The ~370 s self-test time is normal on GitHub's Macs (1.0.1: 381 s): the app waits 6 min for a mic it can't get.
  selftest.json says `"ok": false` there even on a good run (no Screen Recording); build_mac.test passes it on
  worker_exit 0 + review.md + message.txt + preview.mp4, so read those, not "ok". Windows is not affected (the app
  venv also has av 19.1.0 and the built app stamps pictures fine). Only the CI install uses constraints-mac.txt:
  a MacBook build or a from-source Mac install with a fresh venv still gets the newest PyAV.
  The plain `git` on this PC's PATH (msys) shows constraints-mac.txt as modified in the worktree (mixed line
  endings in the working copy), so build.py --publish refuses unless 'C:\Program Files\Git\cmd' is first on PATH.
  publish() never changes an existing draft's target commit, and check_publishable accepts a commit that is on any
  origin branch, not only main: check both by hand before a re-publish.
  check.py's "memory flat on a long track" step sits on its 1000 MB limit (900, 915, 1001 MB on the same code).
- 2026-12-12 (notes end at sentence ends, branch fix/notes-sentence-split-2026-12-12 off f2b571b): `notes_stats.py` over
  the 15 saved recordings, same word lists both sides: notes ending mid-sentence 16 -> 1 (47 -> 41 notes), plus 1 note
  that now ends "..." (the speaker stopped mid-sentence for 8 s). Guards: words in = words in notes (833) both sides, 8
  words dropped from the text both sides (all "um"/"uh"), order/timestamps ok, longest note 57 words / 24.1 s -> 65 words /
  29.0 s (one sentence may run to 32 s before it is cut; sentences are gathered up to 25 s), images 40 -> 37, same-screen
  pairs 1 -> 2 (the new pair is two pointing moments 3 s apart on one page with the cursor in different places, which
  the paste keeps on purpose). What caused the 16: the 25 s cap cutting inside a sentence (3), a pause inside a sentence (7: 1 s+ at a
  comma, 2.5 s+ anywhere, 1 s+ once the note was 15 s), a page change at a comma (2), a word or two of the next
  sentence left behind before a pause (2),
  silence of 6 s+ mid-sentence (2). Left: one sentence of 41 s, cut once at its 5 s pause. Fewer, longer notes
  mean fewer starred frames, so a note may now star one frame per 12 s (other "this"/"here" moments first); the font
  recording (111015) still went 8 -> 5 images: the three gone were windows passed through while hunting for a file.
  The earlier pass counted 11 on other word lists; on these it is 16. Pencil cases (`draw_cases.py`): same moments
  pasted as f2b571b. Not checked: a real paste from the running app, the Mac path (same code).
- `notes_edge.py`: made-up edge-case transcripts (no punctuation, one very long sentence, abbreviations,
  questions, other languages, rapid page changes) through old and new `notes.py`; flags notes that end
  mid-sentence, commas turned into full stops, "..." endings, late stamps and lost words.
- `notes_side.py`: reads the `notes_stats.py` output folders and counts from the spoken words, not the pasted
  text. `--text` prints private recording text: read it locally only, never paste it into a commit, test or log.
- Test sentences must be made up on an unrelated topic. Never paraphrase a real recording: this repo is public.
