"""Replays build.py's --publish guards and the Windows-side publish/dispatch with real git in a temp
clone (origin = a temp bare repo) and gh stubbed. Nothing on GitHub is touched.
Usage: python -I publish_guard_sim.py <app_dir> <scratch_dir>"""
import json, os, shutil, subprocess, sys, types
sys.stdout.reconfigure(encoding="utf-8")
app, scratch = sys.argv[1], sys.argv[2]
G = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
bare, work = os.path.join(scratch, "origin.git"), os.path.join(scratch, "work")
for d in (bare, work):
    shutil.rmtree(d, ignore_errors=True)
os.makedirs(work)


def g(*a, cwd=work):
    return subprocess.run([G, *a], cwd=cwd, capture_output=True, text=True)


g("init", "-q", "--bare", bare, cwd=scratch)
g("init", "-q", "-b", "main")
g("config", "user.email", "t@t"); g("config", "user.name", "t")
for f in ("build.py", "paths.py", "release.json", "VERSION", ".gitignore"):
    shutil.copy(os.path.join(app, f), work)
g("add", "."); g("commit", "-qm", "base"); g("remote", "add", "origin", bare); g("push", "-q", "origin", "main")
sys.path.insert(0, work); os.chdir(work)
import build  # noqa: E402
real_run = subprocess.run


def guard(title, *argv):
    sys.argv = ["build.py", *argv]
    try:
        build.check_publishable("--bump" in argv)
        print("==", title, "-> PASSES guard")
    except SystemExit as e:
        print("==", title, "-> BLOCKED:", str(e).splitlines()[0])


guard("clean, pushed", "--publish")
guard("bump + publish", "--bump", "--publish")
open("VERSION", "w").write("9.9.9\n")
guard("dirty tracked file (VERSION edited)", "--publish")
g("checkout", "--", "VERSION")
open("newmodule.py", "w").write("x=1\n")
guard("untracked new file present", "--publish")
os.remove("newmodule.py")
open("VERSION", "a").write("")
open("paths.py", "a").write("\n# c\n"); g("commit", "-qam", "local only")
guard("commit not pushed", "--publish")
g("push", "-q", "origin", "main")
guard("after push", "--publish")
g("checkout", "-q", "-b", "side"); open("paths.py", "a").write("# d\n"); g("commit", "-qam", "side")
g("push", "-q", "origin", "side")
guard("pushed on a branch other than main", "--publish")
g("checkout", "-q", "main")

# --- publish(): gh stubbed, git real ---
calls = []


def stub(release, dispatch_rc=0):
    st = {"r": release}

    def fake(cmd, *a, **k):
        if cmd[0] == "git":
            return real_run([G, *cmd[1:]], *a, **k)
        calls.append(cmd)
        out, rc = "", 0
        if cmd[:3] == ["gh", "release", "view"]:
            if st["r"] is None:
                rc = 1
            elif "isDraft,assets" in cmd:
                out = json.dumps({"isDraft": st["r"]["isDraft"], "assets": [{"name": n} for n in st["r"]["assets"]]})
            else:
                out = json.dumps({"body": st["r"]["body"]})
        elif cmd[:3] == ["gh", "release", "create"]:
            st["r"] = {"isDraft": True, "assets": [os.path.basename(c) for c in cmd if c.endswith((".exe", ".dmg"))],
                       "body": cmd[cmd.index("--notes") + 1]}
        elif cmd[:3] == ["gh", "release", "upload"]:
            st["r"]["assets"] += [os.path.basename(c) for c in cmd if c.endswith((".exe", ".dmg"))]
        elif cmd[:3] == ["gh", "release", "edit"] and "--notes" in cmd:
            st["r"]["body"] = cmd[cmd.index("--notes") + 1]
        elif cmd[:3] == ["gh", "release", "edit"] and "--draft=false" in cmd:
            st["r"]["isDraft"] = False
        elif cmd[:3] == ["gh", "workflow", "run"]:
            rc = dispatch_rc
        if k.get("check") and rc:
            raise subprocess.CalledProcessError(rc, cmd)
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr="")
    build.subprocess.run = fake
    return st


def show(title, st):
    print("==", title)
    for c in calls:
        print("   ", " ".join(x if len(x) < 60 else x[:57] + "..." for x in c))
    calls.clear()
    print("    release now:", st["r"])


os.makedirs("dist", exist_ok=True)
exe = os.path.join("dist", "Lookhere-Setup-1.0.1.exe"); open(exe, "w").write("x")
dmg = os.path.join("dist", "Lookhere-1.0.1-mac.dmg"); open(dmg, "w").write("x")
st = stub(None)
build.publish([exe], "1.0.1", "Notes for both")
show("A Windows first publish (dispatch ok)", st)
st = stub({"isDraft": True, "assets": ["Lookhere-Setup-1.0.1.exe"], "body": "Old draft notes"})
build.publish([exe], "1.0.1", "New notes")
show("B draft exists with other notes, Windows re-publish with --notes", st)
st = stub({"isDraft": True, "assets": ["Lookhere-Setup-1.0.1.exe"], "body": "Old draft notes"})
build.publish([exe], "1.0.1", "")
show("B2 draft exists, Windows re-publish without --notes", st)
st = stub({"isDraft": True, "assets": ["Lookhere-1.0.1-mac.dmg"], "body": "Mac first\n\n" + build.MAC_NOTES})
build.publish([exe], "1.0.1", "Windows notes")
show("B3 MacBook-fallback dmg first, then Windows with --notes (MAC_NOTES kept?)", st)
st = stub(None, dispatch_rc=1)
build.publish([exe], "1.0.1", "N")
show("C dispatch fails", st)
st = stub({"isDraft": True, "assets": ["Lookhere-Setup-1.0.1.exe"], "body": "N"})
build.publish([dmg], "1.0.1", "")
show("D CI Mac publish onto Windows draft", st)
