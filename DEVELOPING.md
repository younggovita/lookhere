# Developing Lookhere

## Run from source
Windows (Python 3.12, 64-bit):
```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
```
Install ffmpeg (`winget install Gyan.FFmpeg`, or any build on PATH), then run `start.cmd` (tray app, no console) or
`venv\Scripts\python.exe screen_explain.py`.

Mac (macOS 15+, Apple Silicon):
```
python3 -m venv venv && venv/bin/pip install -r requirements.txt
brew install ffmpeg
venv/bin/python screen_explain.py
```
Whatever launches it (Terminal, an editor) needs Screen Recording and Microphone permission, plus
Accessibility for clicks to be logged in the recording.

A source copy keeps recordings, `config.json` and logs next to the code, never self-updates, and
on a PC with an NVIDIA GPU and the `nvidia-*-cu12` CUDA wheels installed (not in
`requirements.txt`) also races a larger speech model
(large-v3-turbo) against the CPU one. Installed copies use `small.en` on the CPU only.

`python screen_explain.py --selftest` records 5 seconds, builds it and checks every output.

## Files
- `screen_explain.py` the app: hotkeys, recorder, tray, events; `process.py <recording_dir>` builds
  a recording (also run as `--worker` by the packaged app); `mic.py` the Mac mic process
- `hud.py` status pill; `draw.py` drawing layer; `history.py` History and Trim; `settings.py`
  Settings window; `traymenu.py` Windows tray menu; `macmenu.py`, `mac.py` the Mac side
- `updater.py` auto-update; `paths.py` where files live; `logo.py` icon; `ding.wav` (`make_ding.py`)
- `build.py`, `installer.iss` Windows installer; `build_mac.py` Mac app and dmg;
  `make_licenses.py` third-party notices

## How it fits together
- Every hotkey, tray click and worker line goes through one queue handled on the Tk thread
  (`App._pump`). The pill and the drawing layer run their own window threads.
- Recording: one ffmpeg per monitor (`ddagrab` on Windows; one shared ffmpeg dropped the second
  monitor to 9-15 fps) or ScreenCaptureKit on a Mac, while Python records the mic, clicks, cursor
  path and key frames. With no usable mic the recording
  carries on without sound.
- Building: a worker process (started when recording starts, so the speech model loads while you
  talk) cuts pauses and trims, transcribes, then `notes.py` groups the words into notes, picks the
  moments (pointing words, clicks, page changes, the cursor stopping; after Mahon's v2), renders a
  full frame and a close-up of each and stars one per note. It prints `PASTE` and the app pastes
  `notes.txt`, the text and the starred frames. Only then is `preview.mp4` rendered (to
  `preview.new.mp4`, swapped in only on success).
- Speech: large-v3-turbo on the GPU raced against small.en on the CPU. GPU = NVIDIA with cuBLAS
  (the source venv's nvidia wheels, or `gpu_libs.py` fetching two DLLs for installed copies) or an
  Apple Silicon Mac (`speech_mlx.py`). A build that says nothing for 15 minutes (longer for long recordings) is
  stopped.
- Long recordings: the speech model builds its features for the whole track at once (~50 MB per minute
  of speech: ~9 GB for 3 h), so `process.transcribe` feeds it pieces of about 5 minutes (`CHUNK_SECONDS`;
  a track under 7.5 minutes is still one piece, exactly as before). Cuts go in the quietest stretch near
  each 5 minutes (`chunk_plan`), where the model has no word to split, so pieces just join end to end. Only
  with no pause to cut in (>= 0.2 s) do two pieces overlap by 10 s and the seam goes in a gap both
  transcripts agree is empty (`_join`; where the two transcripts disagree about the overlap a word or a filler can
  still be lost or doubled, about one per seam in real speech, and only in this rare case). The slower model of the race stops after its current piece once the
  other has won. Memory stays about 0.8 GB (working set; 1.2-1.4 GB committed) over the loaded model for any length.
- Edits (trims) live in `edits.json`; the raw recording is never changed.

## Building and releasing
```
venv\Scripts\python.exe build.py --bump --test           (raise the version, build, test)
git commit -am "Version x.y.z" && git push
venv\Scripts\python.exe build.py --test --publish --notes "What changed"
```
- `--publish` refuses to run with `--bump`, uncommitted changes or an unpushed commit: the release
  tag and the Mac build both come from the commit on GitHub.
- `--bump` raises the version; `--test` installs the new installer into a temp folder, runs the
  self-test from the installed copy and uninstalls it; `--publish` creates GitHub release
  `v<version>` (repo in `release.json`) as a draft with the installer and its SHA-256, or adds the
  files to that draft if it already exists.
- Mac: the Windows `--publish` then starts the **Mac build** workflow
  (`.github/workflows/mac-build.yml`) on GitHub's Apple Silicon runner. It builds the same commit,
  signs and notarises it (secrets `MAC_CERT_P12`, `MAC_CERT_PASSWORD`, `ASC_KEY_P8`, `ASC_KEY_ID`,
  `ASC_ISSUER`), runs the self-test and adds the `.dmg` to the draft, which makes the release live
  (about 30 minutes). Run it by hand from the Actions tab with publish off for a test build.
  `LOOKHERE_NO_MAC_CI=1` skips it; then `venv/bin/python build.py --mac --test --publish` on a Mac
  does the same job. `--publish` publishes the draft once it holds both an `.exe` and a `.dmg`. Releases are immutable once
  published (repo setting), so nothing can be added or swapped after that.
- Installed copies check the latest release at startup and every 3 hours, offer "Update to x.y.z",
  download it, check its SHA-256, install (keeping recordings and settings) and restart. The
  SHA-256 guards against a corrupt download; trust in the release itself rests on the GitHub
  account, so keep two-factor sign-in on it.
- The Windows installer isn't code-signed, so SmartScreen shows "Windows protected your PC" on
  first run (More info > Run anyway).
- `make_licenses.py` (run by the build) writes `licenses\` with every bundled component's licence
  and `THIRD-PARTY-NOTICES.txt`. FFmpeg is GPL v3: the notice names the exact build, links its
  source and carries the written source offer.

## Platform map
| Piece | Windows | Mac |
|---|---|---|
| Screen video | ffmpeg `ddagrab` + NVENC / AMF / QSV / Media Foundation (`ScreenVideo`) | ScreenCaptureKit (`MacScreenVideo`, `mac.ScreenRecording`) |
| Pill and drawing | layered windows hidden from capture (`hud.py`, `draw.py`) | `NSPanel`s via `mac.Overlay` |
| Global hotkeys | `RegisterHotKey` (`SystemHotkey`) | Carbon `RegisterEventHotKey` (`mac.Hotkey`) |
| Clipboard file | `CF_HDROP` | `NSPasteboard` file URL |
| Start at login | HKCU Run value | LaunchAgent |
| Package | PyInstaller + Inno Setup | PyInstaller `.app` in a `.dmg` |

Mac notes: the mic runs in its own process because stopping PortAudio in-process can deadlock in
Core Audio; `.mp4` doesn't survive a hard stop the way `.mkv` does; the pencil cursor relies on a
private window-server property since macOS only lets the front app change the cursor.
`MAC-TO-WINDOWS.md` is the hand-over note from the port.

## Known limits
- English transcription only (`small.en`).
- At 125-200% Windows display scaling the menu, Settings and History windows keep their 100% size
  (small but intact); they don't scale up yet.
- No size cap or maximum length for a recording.
- Without a usable GPU encoder or desktop duplication (some VMs, Windows N, a monitor on a second
  graphics adapter) the preview quietly falls back to a 10 fps slideshow of frames.
- "Start with Windows" doesn't see Task Manager's own Startup disable switch.
- A stroke drawn right across a 4K screen is heavy to fade (it pops rather than fades).
- If the microphone is unplugged mid-recording the voice just ends; if the screen recorder dies
  mid-recording the pill doesn't say so.
- Windows 10 before version 2004 can't hide the pill from recordings.
- Mac: with Screen Recording or Microphone permission off, the pill says which one to switch
  on (screen_blocked / mic_blocked); INSTALL.txt covers granting them.
