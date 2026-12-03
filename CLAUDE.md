# Lookhere: rules for Claude

## Releases: Windows and Mac stay in sync
Every release ships for both platforms. A release is not finished until it has both
`Lookhere-Setup-<version>.exe` and `Lookhere-<version>-mac.dmg` (Morgan, 12 November 2026).

- `--publish` makes a **draft**; the second platform's `--publish` makes it live once it holds both
  the .exe and the .dmg. Releases are immutable once published (repo setting since 27 Nov 2026), so
  the notes must be final before the second upload: write them for both platforms up front.
- **The Mac half runs on GitHub (since 3 Dec 2026), not the MacBook:** the Windows `--publish` starts
  the "Mac build" workflow (.github/workflows/mac-build.yml), which builds, signs, notarises and
  self-tests the dmg from the same commit and adds it to the draft, which then goes live. Watch it
  with `gh run list --workflow mac-build.yml` and tell Morgan when the release is live or if it fails.
  GitHub's Macs can't test live screen and mic capture: changes to mac.py, mic.py or the Mac
  recording path still need a test on the MacBook before release. The first CI-built release is
  also the first whose GPU voice (MLX, a different mlx.metallib from the MacBook build) runs on real
  speech only on users' Macs: after it ships, ask Morgan to update the MacBook and check one paste.
- **Fallback on the Mac:** pull main, then `venv/bin/python build.py --mac --test --publish` (same
  version, no bump), with `LOOKHERE_NO_MAC_CI=1` set on the PC's publish so the workflow doesn't also run.
- Publish from a pushed commit whose `VERSION` matches the release, so the tag points at what was built.
