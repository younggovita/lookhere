r"""Pencil (draw-frame) edge cases on COPIES of real recordings, with the live code (or --app=<old_app copy>).

    venv\Scripts\python.exe -I tools\review\draw_cases.py <scratch_dir> [--app=<dir>]

Each case copies a recording (rebuild.copy), rewrites frame kinds/times/monitors in the copy's events.json,
runs process.py --no-video and prints the paste lines and which star moment each note got.
Cases (frame files are real; relabelling a frame "draw" tests the choice logic, not that lime shows):
  silent_draw    2026-11-30_201447 (no voice): the 6.84 after_click frame becomes a draw frame
  two_notes      2026-11-30_201347: 11.02 (note 1) also a draw frame -> each note should get its own
  burst_spans    2026-11-30_201347: the draws moved to 13.0 (note 1) and 16.0 (note 2), 3 s apart = one burst
  other_monitor  2026-11-30_201347: cursor track at the 21.2 draw moved onto the other monitor
  draw_no_raw    2026-11-30_201347: frames_raw/f00012_draw.jpg deleted (falls back to video/other frame)
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rebuild  # noqa: E402

APP = rebuild.APP
REC = os.path.join(APP, "recordings")
PY = os.path.join(APP, "venv", "Scripts", "python.exe")
if not os.path.exists(PY):  # a worktree has no venv: use the python running this script
    PY = sys.executable
if not os.path.isdir(REC):  # a git worktree: recordings live in the main checkout (git-common-dir's parent)
    import subprocess
    _c = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=APP, capture_output=True, text=True).stdout.strip()
    if _c:
        REC = os.path.join(os.path.dirname(os.path.abspath(os.path.join(APP, _c))), "recordings")


def frame_at(m, t):
    return next(f for f in m["frames"] if abs(f["t"] - t) < 0.01)


def case(name, src, patch, scratch, code):
    dst = os.path.join(scratch, name)
    rebuild.copy(os.path.join(REC, src), dst)
    ev = os.path.join(dst, "events.json")
    with open(ev, encoding="utf-8") as f:
        m = json.load(f)
    patch(m, dst)
    with open(ev, "w", encoding="utf-8") as f:
        json.dump(m, f)
    p = subprocess.run([PY, "-I", os.path.join(code, "process.py"),
                        dst, "--no-video"], cwd=APP, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    print("=== %s  exit %d  (%s)" % (name, p.returncode, dst))
    if p.returncode:
        print(p.stderr[-1500:])
        return
    with open(os.path.join(dst, "message.txt"), encoding="utf-8") as f:
        msg = f.read().splitlines()
    print("\n".join(l for l in msg if l.startswith("[") or "attached" in l))
    with open(os.path.join(dst, "review.md"), encoding="utf-8") as f:
        rv = f.read().splitlines()
    print("\n".join(l for l in rv if l.startswith("### ") or "★" in l or "marks drawn" in l))
    with open(os.path.join(dst, "paste.json"), encoding="utf-8") as f:
        print("paste files:", json.load(f)["files"])


def silent_draw(m, d):
    frame_at(m, 6.84)["kind"] = "draw"


def two_notes(m, d):
    frame_at(m, 11.02)["kind"] = "draw"


def burst_spans(m, d):
    frame_at(m, 18.31)["t"] = 13.0
    frame_at(m, 21.2)["t"] = 16.0
    m["frames"].sort(key=lambda f: f["t"])


def other_monitor(m, d):
    # Relabelling the frame's monitor also fools process.map_outputs (video<->monitor matching),
    # so move the cursor instead: at the 21.2 draw the track says it is on the other monitor.
    m["track"] = [[p[0], p[1] + 2560, p[2]] + list(p[3:]) if abs(p[0] - 21.2) < 0.4 else p for p in m["track"]]


def draw_no_raw(m, d):
    os.remove(os.path.join(d, "frames_raw", "f00012_draw.jpg"))


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # -I ignores PYTHONIOENCODING
    scratch = os.path.abspath(sys.argv[1])
    code = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--app=")), APP)
    for name, src, fn in (("silent_draw", "2026-11-30_201447", silent_draw),
                          ("two_notes", "2026-11-30_201347", two_notes),
                          ("burst_spans", "2026-11-30_201347", burst_spans),
                          ("other_monitor", "2026-11-30_201347", other_monitor),
                          ("draw_no_raw", "2026-11-30_201347", draw_no_raw)):
        case(name, src, fn, scratch, code)


if __name__ == "__main__":
    main()
