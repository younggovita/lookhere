r"""Picture of one Lookhere window, without recording the screen: the window opens fully transparent
(invisible, never focused) and Windows draws just that window into a bitmap (PrintWindow), so nothing
else on the desktop is captured. Mic names, the folder path and autostart are generic stand-ins.

    venv\Scripts\python.exe -I tools\review\ui_shot.py settings <out.png> [--theme dark|light] [--paste-images N]

Windows only. Uses a stub app (no tray, no hotkeys, no recorder, no clipboard). config.json is never
written: CONFIG is changed in memory only.
"""
import ctypes
import os
import queue
import sys

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, APP)


def grab(top, path):
    from PIL import Image
    top.update()
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    hwnd = user32.GetParent(top.winfo_id()) or top.winfo_id()

    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.r - r.l, r.b - r.t
    hdc = user32.GetWindowDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    user32.PrintWindow(hwnd, mem, 2)  # PW_RENDERFULLCONTENT

    class BMI(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("w", ctypes.c_int32), ("h", ctypes.c_int32), ("planes", ctypes.c_uint16),
                    ("bits", ctypes.c_uint16), ("comp", ctypes.c_uint32), ("rest", ctypes.c_uint32 * 5)]
    bmi = BMI(ctypes.sizeof(BMI), w, -h, 1, 32, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB").save(path)
    return w, h


def main():
    what, out = sys.argv[1], os.path.abspath(sys.argv[2])
    args = sys.argv[3:]
    import tkinter as tk
    import screen_explain as se
    import hud
    if "--theme" in args:
        se.CONFIG["theme"] = args[args.index("--theme") + 1]
    if "--paste-images" in args:
        se.CONFIG["paste_images"] = int(args[args.index("--paste-images") + 1])
    # generic stand-ins: the picture may end up in the public repo, so no real device names or paths
    se.input_devices = lambda: ["USB Microphone", "Headset Microphone"]
    se.CONFIG["recordings_dir"] = r"C:\Users\you\AppData\Local\Lookhere\recordings"
    se.autostart_enabled = lambda: True
    tk.Misc.focus_force = lambda self: None  # never take the keyboard from the app in front
    _Top = tk.Toplevel

    class Hidden(_Top):  # transparent from its first frame: no flash on screen
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.attributes("-alpha", 0.0)
    tk.Toplevel = Hidden
    try:
        hud.apply_theme(se.CONFIG["theme"])
    except Exception:
        pass

    class Stub:
        root = tk.Tk()
        events = queue.Queue()
        capture = None

        def label(self, key):
            return se.CONFIG[key].replace("<", "").replace(">", "").title()
    app = Stub()
    app.root.withdraw()
    if what != "settings":
        raise SystemExit("only 'settings' so far")
    import settings
    win = settings.SettingsWindow(app)
    # fully transparent (nobody sees it) but on-screen, so Windows paints every part of it
    win.top.attributes("-alpha", 0.0)
    win.top.update()
    win.top.after(400, win.top.quit)
    win.top.mainloop()
    print("saved %s %dx%d" % ((out,) + grab(win.top, out)))
    win.top.destroy()
    app.root.destroy()


if __name__ == "__main__":
    main()
