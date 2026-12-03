# Lookhere

Point at your screen, say what's wrong, paste it into any AI chat.

Press **Ctrl+Alt+H**, talk through a problem while you click around, press **Ctrl+Alt+H** again.
A few seconds later your notes and the key screenshots are on your clipboard: press **Ctrl+V** in
any chat (Claude, ChatGPT...).

Windows 10/11 (64-bit) and macOS 15+ (Apple Silicon). On a Mac, use Ctrl+Option instead of Ctrl+Alt
and paste with Cmd+V.

## Download
[Latest release](https://github.com/younggovita/lookhere/releases/latest): `Lookhere-Setup-<version>.exe`
for Windows, `Lookhere-<version>-mac.dmg` for a Mac. [INSTALL.txt](INSTALL.txt) walks through the
install prompts and uninstalling. Installed copies update themselves (tray or menu bar icon >
**Update to**).

## While recording
| Key | Does |
|---|---|
| **Ctrl+Alt+H** | start / finish |
| **Ctrl+Alt+P** | pause / resume (paused parts are left out) |
| **Ctrl+Alt+M** | draw on screen; your marks become that note's picture |
| **Esc** twice | scrap the recording |

A small pill at the top of the screen shows what's happening and has the same buttons. It never
shows up in recordings. Change the shortcuts in Settings > Shortcuts.

## What the AI gets
- **Your notes as text**, timed, grouped around what was on screen (also attached as `notes.txt`).
- **Up to 9 key screenshots**, one per note: a close-up where you said "this" or "here", or the
  whole screen after a click or page change. Red rings are clicks, yellow your cursor.
- For tools that open files (Claude Code, Codex): `review.md` in the recording folder lists every
  note with all its frames.
- A video (`preview.mp4`) is still made a few seconds later, for replaying from History.

## Privacy
- Everything stays on your computer. A recording leaves only when you paste it somewhere.
- Recorded: every monitor, the chosen mic, clicks, the cursor and the front window's title. Never
  keystrokes. Anything on screen can end up in the pictures, so close private things first.
- Speech is transcribed on your computer (Whisper, English only for now).
- Online only for: the update check (startup and every 3 hours; `"check_updates": false` turns it
  off) and a one-time download of the speech models (plus NVIDIA's cuBLAS from PyPI on a PC with an
  NVIDIA card; `"gpu_speech": false` skips the larger model).
- No telemetry, no accounts. Recordings older than 30 days are deleted (`keep_days`).

## Where things are
Recordings, `config.json` and logs: `%LOCALAPPDATA%\Lookhere` on Windows,
`~/Library/Application Support/Lookhere` on a Mac. Speech models: `~/.cache/huggingface`.
Settings are in the menu (right-click the tray icon, or click the menu bar icon on a Mac).
`config.json` also takes `vocabulary` (names the transcript should spell right, e.g.
`["Figma", "Kubernetes"]`) and `paste_images` (default 9).

Something wrong? Check `screen-explain.log` there, or
[open an issue](https://github.com/younggovita/lookhere/issues).

## Developing
Running from source, building and releasing: [DEVELOPING.md](DEVELOPING.md).

## Credits
**Mahon** ([pastagotsauce](https://github.com/pastagotsauce)): his Lookhere v2 is where 1.0's paste
comes from (timed notes plus key frames instead of a video), along with grouping speech into notes
around page changes and running Whisper large-v3-turbo on a Mac's GPU with MLX.

## Licence
MIT ([LICENSE](LICENSE)). The installers bundle third-party software under its own licences,
including FFmpeg (GPL v3); every notice ships with the app (Start menu > Lookhere licences on
Windows).
