r"""Make a throwaway copy of the app's code at an older git revision, to compare outputs before/after a fix.

    venv\Scripts\python.exe -I tools\review\old_app.py <rev> <dest_dir>
    venv\Scripts\python.exe -I tools\review\rebuild.py <recording> <scratch> --app=<dest_dir>

Copies every top-level *.py, VERSION and a read-only copy of config.json (the word list shapes the
transcript) into <dest_dir>, then overwrites each tracked *.py with its text at <rev> (git show,
read-only on the repo). The copy's venv is the real one (rebuild.py always uses APP\venv).
"""
import os
import shutil
import subprocess
import sys

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GIT = r"C:\Program Files\Git\cmd\git.exe"


def main():
    rev, dst = sys.argv[1], os.path.abspath(sys.argv[2])
    if os.path.commonpath([APP, dst]) == APP:
        sys.exit("dest must be outside the app folder")
    os.makedirs(dst, exist_ok=True)
    for n in os.listdir(APP):
        if n.endswith(".py") or n in ("VERSION", "config.json", "ding.wav"):
            shutil.copy2(os.path.join(APP, n), os.path.join(dst, n))
    tracked = subprocess.run([GIT, "ls-tree", "--name-only", rev], cwd=APP, capture_output=True,
                             text=True, check=True).stdout.split()
    for n in tracked:
        if n.endswith(".py"):
            txt = subprocess.run([GIT, "show", "%s:%s" % (rev, n)], cwd=APP, capture_output=True, check=True).stdout
            with open(os.path.join(dst, n), "wb") as f:
                f.write(txt)
    print("old app at", dst, "rev", rev)


if __name__ == "__main__":
    main()
