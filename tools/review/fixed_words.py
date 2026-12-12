"""Run process.py (any revision) on a COPY with a FIXED word list, so before/after pastes differ only by code.

    python -I tools\\review\\fixed_words.py <app_code_dir> <copy_dir> <words.json> [--config=<config.json>]

If words.json does not exist, the real speech race runs once and its words are saved there; every later call
(e.g. with an old_app.py copy as <app_code_dir>) reuses them. GPU/CPU race results differ run to run, so this is
the only fair way to diff message.txt / attached images across revisions. Always --no-video. The copy is made
by rebuild.py's copy()/apply() (call rebuild.py first, or copy by hand); this script only runs the worker.
--config points load_config at a config.json (e.g. the main checkout's, read-only) for the word list / paste_images.
--cpu-only (when words.json is being made) records the CPU model's words: what an installed copy without cuBLAS hears.
"""
import json
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    code, rec, wpath = (os.path.abspath(a) for a in args[:3])
    cfg = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--config=")), None)
    sys.path.insert(0, code)
    os.chdir(code)
    import process
    if cfg:
        with open(cfg, encoding="utf-8") as f:
            data = json.load(f)
        process.load_config = lambda *a, **k: data
    if os.path.exists(wpath):
        with open(wpath, encoding="utf-8") as f:
            saved = json.load(f)
        process.transcribe_race = lambda *a, **k: (saved["words"], saved["model"])
        process.load_models = lambda *a, **k: []
    else:
        if "--cpu-only" in sys.argv:  # the words a PC without an NVIDIA card gets (small.en), no GPU/CPU race
            process.MODELS = [m for m in process.MODELS if m[1] == "cpu"]
        real = process.transcribe_race

        def record(*a, **k):
            words, model = real(*a, **k)
            with open(wpath, "w", encoding="utf-8") as f:
                json.dump({"words": words, "model": model}, f)
            return words, model
        process.transcribe_race = record
    sys.argv = ["process.py", rec, "--no-video"]
    process.main()


if __name__ == "__main__":
    main()
