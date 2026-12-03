import sys, json, subprocess, types, os
sys.stdout.reconfigure(encoding="utf-8")
app = sys.argv[1]; sys.path.insert(0, app)
import build
calls = []
WIN = "Lookhere-Setup-1.0.1" + ".exe"


def base(c):
    return c.replace("\\", "/").split("/")[-1]


def scenario(release):
    st = {"r": release}

    def fake(cmd, *a, **k):
        calls.append(cmd)
        out = ""; rc = 0
        if cmd[:3] == ["gh", "release", "view"]:
            if st["r"] is None:
                rc = 1
            elif "isDraft,assets" in cmd:
                out = json.dumps({"isDraft": st["r"]["isDraft"], "assets": [{"name": n} for n in st["r"]["assets"]]})
            else:
                out = json.dumps({"body": st["r"]["body"]})
        elif cmd[:3] == ["gh", "release", "create"]:
            st["r"] = {"isDraft": True, "assets": [base(c) for c in cmd if c.endswith((".exe", ".dmg"))],
                       "body": cmd[cmd.index("--notes") + 1]}
        elif cmd[:3] == ["gh", "release", "upload"]:
            st["r"]["assets"] += [base(c) for c in cmd if c.endswith((".exe", ".dmg"))]
        elif cmd[:3] == ["gh", "release", "edit"] and "--notes" in cmd:
            st["r"]["body"] = cmd[cmd.index("--notes") + 1]
        elif cmd[:3] == ["gh", "release", "edit"] and "--draft=false" in cmd:
            st["r"]["isDraft"] = False
        elif cmd[:2] == ["git", "rev-parse"]:
            out = "abc123\n"
        if k.get("check") and rc:
            raise subprocess.CalledProcessError(rc, cmd)
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr="")
    build.subprocess.run = fake
    return st


def show(title, st):
    print("==", title)
    for c in calls:
        print("   ", " ".join(x if len(x) < 50 else x[:47] + "..." for x in c))
    calls.clear()
    print("    release now:", None if st["r"] is None else {k: (v[:70] if isinstance(v, str) else v) for k, v in st["r"].items()})


os.chdir(app)
st = scenario(None)
build.publish([os.path.join(app, "dist", WIN)], "1.0.1", "Notes for both")
show("1 Windows first publish, no release yet", st)
build.publish(["dist/Lookhere-1.0.1-mac.dmg"], "1.0.1", "")
show("1b then Mac CI publish onto that draft", st)
st = scenario(None)
build.publish(["dist/Lookhere-1.0.1-mac.dmg"], "1.0.1", "")
show("2 Mac CI publish=true with no draft yet (manual dispatch)", st)
build.publish([os.path.join(app, "dist", WIN)], "1.0.1", "Real notes for both")
show("2b then Windows publish: its notes", st)
st = scenario({"isDraft": False, "assets": ["Lookhere-Setup-1.0.0.exe", "Lookhere-1.0.0-mac.dmg"], "body": "x"})
build.publish(["dist/Lookhere-1.0.0-mac.dmg"], "1.0.0", "")
show("3 Mac CI built the pre-bump commit (VERSION 1.0.0, release already LIVE)", st)
