"""One-command check for Lookhere: compile, unit tests, smoke rebuilds. Prints PASS or FAIL, exit 0 / 1.

    venv\\Scripts\\python.exe -I tools\\review\\check.py [--quick] [--live-clipboard] [--recording <dir>]
    venv/bin/python -I tools/review/check.py ...   (Mac)

Never records the real screen or mic, never touches the clipboard (the clipboard test holds it open
only, and stubs the rest), never writes to recordings\\ or config.json. Scratch goes to a temp folder
that is deleted at the end.

Steps
  1. compile      every .py in the app compiles
  2. unit tests   tools/review/test_*.py (grouping, paste text, clipboard payload, no-mic recorder,
                  damaged config.json, old-recording cleanup, long-recording memory)
  3. smoke        process.py (the real worker, speech model and all) on COPIES of a saved recording:
                  plain, no mic, no clicks, no screen video, one monitor, trimmed, paused,
                  and plain again from a folder with a non-English, spaced name.
                  Each must exit 0, write paste.json with notes.txt + at most 9 images that exist, and the
                  source recording must be byte-identical afterwards. --quick skips this step.
The reference recording is recordings\\2026-11-13_135649 (found in the app folder, or the main checkout
when run from a git worktree); pass --recording for another.

--live-clipboard also runs the one test that holds the real Windows clipboard from a second process
(saves and restores its text; skips if it holds files or an image).
The real end-to-end self-test (screen_explain.py --selftest) records the screen and mic for 5 s, so it is
NOT part of this script: run it by hand only when Morgan has allowed it.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.dirname(os.path.abspath(__file__))
REF = "2026-11-13_135649"
results = []


def say(name, ok, detail=""):
    results.append((name, ok, detail))
    print("%-5s %s%s" % ("PASS" if ok else "FAIL", name, ("  - " + detail) if detail else ""), flush=True)


def tree_hash(path):
    h = hashlib.sha1()
    for root, dirs, files in os.walk(path):
        dirs.sort()
        for n in sorted(files):
            p = os.path.join(root, n)
            h.update(os.path.relpath(p, path).encode("utf-8", "replace"))
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
    return h.hexdigest()[:12]


def find_recording(arg):
    if arg:
        return os.path.abspath(arg)
    cands = [os.path.join(APP, "recordings", REF)]
    try:  # a git worktree keeps its recordings (gitignored) in the main checkout
        common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=APP, capture_output=True,
                                text=True).stdout.strip()
        if common:
            cands.append(os.path.join(os.path.dirname(os.path.abspath(os.path.join(APP, common))), "recordings", REF))
    except OSError:
        pass
    return next((c for c in cands if os.path.isdir(c)), None)


def step_compile():
    bad = []
    for n in sorted(os.listdir(APP)):
        if n.endswith(".py"):
            try:
                with open(os.path.join(APP, n), "rb") as f:
                    compile(f.read(), n, "exec")
            except (SyntaxError, ValueError) as e:
                bad.append("%s: %s" % (n, e))
    say("compile", not bad, "; ".join(bad))


def step_tests():
    t = time.monotonic()
    r = subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", HERE, "-p", "test_*.py", "-v"],
                       cwd=APP, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8", LOOKHERE_TEST_CLIPBOARD="1" if "--live-clipboard" in sys.argv else "0"),
                       timeout=900)
    out = r.stderr + r.stdout
    tail = [l for l in out.splitlines() if l.startswith(("FAIL:", "ERROR:", "Ran ", "OK", "FAILED"))]
    say("unit tests", r.returncode == 0, "%s (%.0fs)" % (" | ".join(tail[-8:]), time.monotonic() - t))
    if r.returncode:
        print(out[-4000:])


def run_variant(rec, scratch, variants, label):
    code = subprocess.run([sys.executable, "-I", os.path.join(HERE, "rebuild.py"), rec, scratch, *variants],
                          cwd=APP, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=1200)
    dst = os.path.join(scratch, "-".join(sorted(variants)) or "plain")
    problems = []
    if "exit: 0" not in code.stdout:
        problems.append("worker did not exit 0: " + (code.stdout[-300:] + code.stderr[-300:]).replace("\n", " "))
    else:
        try:
            with open(os.path.join(dst, "paste.json"), encoding="utf-8") as f:
                files = json.load(f)["files"]
            if not files or files[0] != "notes.txt":
                problems.append("paste.json should start with notes.txt: %r" % files[:2])
            if len(files) > 10:
                problems.append("%d files attached, ChatGPT takes about 10" % len(files))
            missing = [x for x in files if not os.path.exists(os.path.join(dst, x))]
            if missing:
                problems.append("missing attachments %r" % missing)
            with open(os.path.join(dst, "message.txt"), encoding="utf-8") as f:
                if len(f.read().strip()) < 40:
                    problems.append("message.txt nearly empty")
        except (OSError, ValueError, KeyError) as e:
            problems.append("no usable paste.json: %r" % e)
    say("smoke: " + label, not problems, "; ".join(problems))


def step_smoke(rec_arg):
    rec = find_recording(rec_arg)
    if not rec:
        say("smoke", False, "reference recording %s not found (pass --recording)" % REF)
        return
    before = tree_hash(rec)
    scratch = tempfile.mkdtemp(prefix="lookhere-check-")
    try:
        for variants, label in [((), "plain"), (("nomic",), "no mic"), (("noclicks",), "no clicks"),
                                (("novideo",), "no screen video"), (("onemon",), "one monitor"),
                                (("trim",), "trimmed"), (("pauses",), "paused")]:
            run_variant(rec, scratch, variants, label)
        odd = os.path.join(scratch, "Zoë 山田 – test folder")  # non-English, spaces, en dash
        os.makedirs(odd)
        run_variant(rec, odd, (), "non-English folder name")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    say("source recording untouched", tree_hash(rec) == before, "hash %s" % before)


def main():
    quick = "--quick" in sys.argv
    rec_arg = next((sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--recording"), None)
    step_compile()
    step_tests()
    if not quick:
        step_smoke(rec_arg)
    bad = [n for n, ok, _ in results if not ok]
    print("\n%s: %d checks, %d failed%s" % ("FAIL" if bad else "PASS", len(results), len(bad),
                                           " (" + ", ".join(bad) + ")" if bad else ""))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
