"""Unit tests for Lookhere that never touch the real screen, mic, clipboard or Morgan's recordings.

Run through check.py, or directly:  venv\\Scripts\\python.exe -m unittest discover -s tools/review -p "test_*.py"
Everything that would record, paste or delete is stubbed or pointed at a temp folder.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest

APP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, APP)

import notes  # noqa: E402  (pure: PIL + numpy only)
import paths  # noqa: E402

try:
    import screen_explain as se  # noqa: E402  (imports Tk/pystray/pynput but starts nothing)
except Exception as e:  # pragma: no cover
    se = None
    SE_ERROR = repr(e)


def W(word, start, end):
    return {"word": word, "start": start, "end": end}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lookhere-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)


class NotesText(unittest.TestCase):
    def test_fmt_parse_roundtrip(self):
        self.assertEqual(notes.fmt(0), "0:00")
        self.assertEqual(notes.fmt(-5), "0:00")
        self.assertEqual(notes.fmt(83.9), "1:23")
        self.assertEqual(notes.parse_time("1:23"), 83)
        self.assertEqual(notes.parse_time("1:02:03"), 3723)
        with self.assertRaises(ValueError):
            notes.parse_time("abc")

    def test_fmt_hour_plus(self):
        # a 75 minute recording reads "75:10", still unambiguous
        self.assertEqual(notes.fmt(75 * 60 + 10), "75:10")

    def test_group_notes_empty_and_single(self):
        self.assertEqual(notes.group_notes([]), [])
        one = notes.group_notes([W("hello", 0.0, 0.4)])
        self.assertEqual(len(one), 1)
        self.assertEqual(one[0]["text"], "Hello")  # a note opens a sentence: capitalised

    def test_group_notes_long_talk_is_capped(self):
        words = [W("w%d" % i, i * 0.5, i * 0.5 + 0.4) for i in range(400)]  # 200 s of nonstop talk
        out = notes.group_notes(words)
        self.assertGreater(len(out), 6)
        self.assertTrue(all(n["end"] - n["start"] <= 26 for n in out))
        self.assertEqual(sum(len(n["words"]) for n in out), 400)

    def test_group_notes_hours_is_fast(self):
        words = [W("w%d" % i, i * 0.5, i * 0.5 + 0.4) for i in range(40000)]  # about 5.5 hours of words
        t = time.monotonic()
        notes.group_notes(words)
        self.assertLess(time.monotonic() - t, 10)

    def test_paste_text_without_images_or_notes(self):
        text = notes.paste_text([], "2026-12-04 10:00", 0.0, 0, 0, "review.md", "preview.mp4", [])
        self.assertIn("Screen recording", text)
        self.assertNotIn("attached image", text)

    def test_paste_text_one_vs_many_images(self):
        en = {"kind": "note", "note": {"start": 1.0, "text": "look here"}, "lo": 0, "hi": 5,
              "anchors": [{"t": 2.0, "kind": "word", "attached": True}]}
        one = notes.paste_text([en], "x", 60, 1, 1, "r.md", "p.mp4", [])
        self.assertIn("The attached image is the key moment", one)
        many = notes.paste_text([en], "x", 60, 3, 3, "r.md", "p.mp4", [])
        self.assertIn("The 3 attached images", many)

    def test_silent_text(self):
        en = {"anchors": [{"kind": "click"}, {"kind": "click"}], "lo": 0, "hi": 10}
        self.assertIn("2 clicks", notes.silent_text(en, []))
        self.assertEqual(notes.silent_text({"anchors": [], "lo": 0, "hi": 1}, []), "(no talking)")


def talk(text, start=0.0, step=0.4, pauses=None):
    """Words of `text` one every `step` s; pauses = {word index: extra seconds before that word}."""
    out, t = [], start
    for i, w in enumerate(text.split()):
        t += (pauses or {}).get(i, 0.0)
        out.append(W(w, t, t + step * 0.8))
        t += step
    return out


class CleanerNotes(unittest.TestCase):
    def test_fillers_and_stutters_dropped_words_kept(self):
        ws = talk("um so the the button uh is broken um.")
        self.assertEqual(notes.clean_text(ws), "So the button is broken.")
        self.assertEqual(len(ws), 9)  # the words (and their times) are untouched

    def test_stutter_keeps_punctuation_and_real_repeats(self):
        self.assertEqual(notes.clean_text(talk("it is is.")), "It is.")
        self.assertEqual(notes.clean_text(talk("that, that one")), "That, that one")  # a deliberate repeat stays
        self.assertEqual(notes.clean_text(talk("mid sentence"), capital=False), "mid sentence")
        self.assertEqual(notes.clean_text(talk("that that is it")), "That that is it")  # can be meant
        self.assertEqual(notes.clean_text(talk("I had had enough")), "I had had enough")
        self.assertEqual(notes.clean_text(talk("no no no")), "No no no")
        self.assertEqual(notes.clean_text(talk("um.")), "Um.")  # a note that was only a filler isn't emptied

    def test_short_breath_mid_sentence_does_not_split(self):
        # 8 s of words, a 2 s pause after "oval" (no punctuation), then the sentence goes on
        ws = talk("second design will be this same oval", step=1.0) + \
            talk("shape but we go floral with a crimped exterior line.", start=9.0, step=0.5)
        out = notes.group_notes(ws)
        self.assertEqual(len(out), 1, [n["text"] for n in out])

    def test_pause_after_sentence_end_still_splits(self):
        ws = talk("this is the first thing I want to say today.", step=0.8) + \
            talk("and here is a second separate thought for you.", start=9.0, step=0.8)
        out = notes.group_notes(ws)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[1]["text"].startswith("And"))  # after a full stop: a new sentence, capitalised

    def test_long_pause_splits_even_mid_sentence(self):
        ws = talk("one two three four five six seven eight", step=1.0) + talk("nine ten eleven twelve", start=11.5)
        self.assertEqual(len(notes.group_notes(ws)), 2)

    def test_capped_note_splits_at_its_last_sentence_end(self):
        ws = talk("a b c d e f g h i j k l m n o p q r s t. u v w x y z " + "x " * 40 + "end")
        out = notes.group_notes(ws)  # 0.4 s a word: the 25 s cap falls mid-way through the second sentence
        self.assertTrue(out[0]["text"].endswith("t."), out[0]["text"])
        self.assertTrue(out[1]["text"].startswith("U v"), out[1]["text"])  # a new sentence: capitalised
        self.assertEqual(sum(len(n["words"]) for n in out), len(ws))

    def test_capped_note_without_sentence_end_splits_at_longest_pause(self):
        ws = talk(" ".join("w%d" % i for i in range(80)), pauses={30: 0.8})  # 32 s, one 0.8 s pause
        out = notes.group_notes(ws)
        self.assertEqual(out[0]["words"][-1]["word"], "w29")
        self.assertFalse(out[1]["text"][:1].isupper())  # mid-sentence: not capitalised


class SmarterPicks(Tmp):
    def frames(self, sizes, title="Shop - Google Chrome", t0=10.0, step=0.5):
        out = []
        for i, kb in enumerate(sizes):
            name = "f%02d.jpg" % i
            with open(os.path.join(self.tmp, "frames_raw", name), "wb") as fh:
                fh.write(b"x" * kb * 1000)
            out.append({"file": name, "t": t0 + i * step, "kind": "change", "monitor": 1, "window": title})
        return out

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.tmp, "frames_raw"))

    def test_settle_waits_for_the_page_to_draw(self):
        fr = self.frames([120, 250, 255, 300, 400, 410, 405])
        t = notes.settle({"t": 10.0, "kind": "page"}, fr, [], self.tmp)
        self.assertEqual(t, 12.0)  # first frame with >= 90% of the most detailed one (410 kB)

    def test_settle_stops_at_the_next_click_and_page(self):
        fr = self.frames([120, 250, 255, 300, 400, 410, 405])
        self.assertEqual(notes.settle({"t": 10.0, "kind": "page"}, fr, [{"t": 11.2}], self.tmp), 10.5)
        fr[4]["window"] = "Other page"
        self.assertLessEqual(notes.settle({"t": 10.0, "kind": "page"}, fr, [], self.tmp), 11.5)

    def test_settle_never_goes_back_and_copes_with_nothing(self):
        self.assertEqual(notes.settle({"t": 5.0, "kind": "page"}, [], [], self.tmp), 5.0)
        fr = self.frames([400, 120])
        self.assertEqual(notes.settle({"t": 10.0, "kind": "page"}, fr, [], self.tmp), 10.0)

    def test_pick_spread_skips_same_screen(self):
        stars = [{"t": float(i), "kind": "word", "strong": True, "scr": i % 3} for i in range(6)]
        same = lambda a, b: a["scr"] == b["scr"]  # noqa: E731
        got = notes.pick_spread(stars, 5, same)
        self.assertEqual(len(got), 3)
        self.assertEqual(len({a["scr"] for a in got}), 3)
        self.assertEqual(len(notes.pick_spread(stars, 5)), 5)  # without the check: as before

    def test_same_screen_signature(self):
        from PIL import Image
        a, b, c = (os.path.join(self.tmp, n) for n in ("a.jpg", "b.jpg", "c.jpg"))
        Image.new("RGB", (320, 180), (200, 200, 200)).save(a)
        Image.new("RGB", (320, 180), (202, 200, 200)).save(b)
        Image.new("RGB", (320, 180), (40, 40, 40)).save(c)
        sa, sb, sc = (notes.signature(p) for p in (a, b, c))
        self.assertTrue(notes.same_screen(sa, sb))
        self.assertFalse(notes.same_screen(sa, sc))
        self.assertIsNone(notes.signature(os.path.join(self.tmp, "missing.jpg")))
        self.assertFalse(notes.same_screen(sa, None))

    def test_paste_lines_name_their_image(self):
        a1 = {"t": 20.0, "kind": "word", "label": '"this"', "attached": 1, "window": "Pin on Embosser - Google Chrome"}
        a2 = {"t": 40.0, "kind": "page", "label": "page: x", "star": "x", "same_as": 1}
        ens = [{"kind": "note", "note": {"start": 18.0, "text": "Like this one."}, "lo": 0, "hi": 30, "anchors": [a1]},
               {"kind": "note", "note": {"start": 38.0, "text": "Same again."}, "lo": 30, "hi": 50, "anchors": [a2]}]
        text = notes.paste_text(ens, "x", 60, 1, 2, "r.md", "p.mp4", [])
        self.assertIn('[0:18] Like this one.  [image 1 · 0:20 · where I said "this" · on "Pin on Embosser"]', text)
        self.assertIn("[0:38] Same again.  [same screen as image 1]", text)

    def test_window_at_and_short_title(self):
        ws = [{"t": 0.0, "title": "(3) Inbox - Google Chrome"}, {"t": 10.0, "title": "Docs"}]
        self.assertEqual(notes.short_title(notes.window_at(ws, 5)), "Inbox")
        self.assertEqual(notes.window_at(ws, 10.1), "Docs")
        self.assertIsNone(notes.window_at([], 1))
        self.assertEqual(len(notes.short_title("x" * 200)), 60)


@unittest.skipIf(se is None, "screen_explain failed to import")
class PasteImagesSetting(unittest.TestCase):
    def test_paste_images_reads_config_safely(self):
        old = se.CONFIG.get("paste_images")
        self.addCleanup(se.CONFIG.__setitem__, "paste_images", old)
        for value, want in ((4, 4), (0, 0), ("15", 15), ("lots", 9), (None, 9), (-3, 0)):
            se.CONFIG["paste_images"] = value
            self.assertEqual(se.paste_images(), want, value)

    def test_settings_choices_are_whole_numbers(self):
        import settings
        self.assertEqual([v for _, v in settings.PASTE_CHOICES], [0, 4, 9, 15])


class PathsAndWorker(unittest.TestCase):
    def test_worker_cmd_keeps_non_english_path_intact(self):
        rec = os.path.join("C:\\", "Users", "Zoë 山田", "Lookhere", "recordings", "2026-12-04_101500")
        cmd = paths.worker_cmd(rec, ["--wait"])
        self.assertIn(rec, cmd)  # a list: no shell quoting to mangle it
        self.assertEqual(cmd[-1], "--wait")


@unittest.skipIf(se is None, "screen_explain failed to import")
class Clipboard(Tmp):
    """App._to_clipboard with set_clipboard stubbed: nothing touches the real clipboard."""

    def run_to_clipboard(self, rec, ret=True):
        calls = []
        orig = se.set_clipboard
        se.set_clipboard = lambda text, files=(): calls.append((text, list(files))) or ret
        try:
            ok = se.App._to_clipboard(None, rec)
        finally:
            se.set_clipboard = orig
        return ok, calls

    def make_rec(self, name="2026-12-04_101500", message="notes here", files=("notes.txt",)):
        rec = os.path.join(self.tmp, name)
        os.makedirs(rec)
        if message is not None:
            with open(os.path.join(rec, "message.txt"), "w", encoding="utf-8") as f:
                f.write(message)
        for fn in files:
            with open(os.path.join(rec, fn), "w", encoding="utf-8") as f:
                f.write("x")
        with open(os.path.join(rec, "paste.json"), "w", encoding="utf-8") as f:
            json.dump({"files": list(files)}, f)
        return rec

    def test_normal(self):
        rec = self.make_rec()
        ok, calls = self.run_to_clipboard(rec)
        self.assertTrue(ok)
        self.assertEqual(calls[0][0], "notes here")
        self.assertEqual(calls[0][1], [os.path.join(rec, "notes.txt")])

    def test_non_english_folder(self):
        rec = self.make_rec(name="録画 Zoë ñ")
        ok, calls = self.run_to_clipboard(rec)
        self.assertTrue(ok)
        self.assertTrue(os.path.exists(calls[0][1][0]))

    def test_clipboard_refuses(self):
        rec = self.make_rec()
        ok, _ = self.run_to_clipboard(rec, ret=False)
        self.assertFalse(ok)  # caller shows "Couldn't reach the clipboard"

    def test_damaged_paste_json_falls_back_to_video_or_false(self):
        rec = self.make_rec()
        with open(os.path.join(rec, "paste.json"), "w") as f:
            f.write("{not json")
        ok, calls = self.run_to_clipboard(rec)
        self.assertFalse(ok)  # no preview.mp4 either
        with open(os.path.join(rec, "preview.mp4"), "wb") as f:
            f.write(b"x")
        ok, calls = self.run_to_clipboard(rec)
        self.assertTrue(ok)
        self.assertEqual(calls[0][1], [os.path.join(rec, "preview.mp4")])

    def test_missing_message_uses_fallback_text(self):
        rec = self.make_rec(message=None)
        ok, calls = self.run_to_clipboard(rec)
        self.assertTrue(ok)
        self.assertTrue(calls[0][0])

    def test_paste_json_wrong_shapes(self):
        rec = self.make_rec()
        for bad in ('[]', '{"files": 5}', '{"files": null}', '{"nofiles": 1}', '"str"'):
            with open(os.path.join(rec, "paste.json"), "w") as f:
                f.write(bad)
            try:
                self.run_to_clipboard(rec)
            except Exception as e:  # a recording folder with a hand-damaged file must not crash the app
                self.fail("paste.json %s raised %r" % (bad, e))

    @unittest.skipUnless(os.environ.get("LOOKHERE_TEST_CLIPBOARD") == "1" and os.name == "nt",
                         "touches the real clipboard: run check.py --live-clipboard")
    def test_real_set_clipboard_reports_failure_when_clipboard_is_held(self):
        """Another APP holding the clipboard (a separate process here): set_clipboard must return False,
        not hang, not raise. Saves the clipboard's text first and puts it back; skipped when the
        clipboard holds anything but text (files, images) because that can't be restored."""
        import ctypes
        import ctypes.wintypes as wt
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        u32.OpenClipboard.argtypes = [wt.HWND]
        u32.GetClipboardData.restype = wt.HANDLE
        u32.GetClipboardData.argtypes = [wt.UINT]
        k32.GlobalLock.restype = wt.LPVOID
        k32.GlobalLock.argtypes = [wt.HGLOBAL]
        k32.GlobalUnlock.argtypes = [wt.HGLOBAL]
        self.assertTrue(u32.OpenClipboard(None))
        try:
            fmts, f = [], 0
            while True:
                f = u32.EnumClipboardFormats(f)
                if not f:
                    break
                fmts.append(f)
            if any(x in (15, 2, 8, 17) for x in fmts):  # CF_HDROP, CF_BITMAP, CF_DIB, CF_DIBV5
                self.skipTest("the clipboard holds files or an image: not touching it")
            saved = None
            if 13 in fmts:
                h = u32.GetClipboardData(13)
                p = k32.GlobalLock(h)
                saved = ctypes.wstring_at(p)
                k32.GlobalUnlock(h)
        finally:
            u32.CloseClipboard()
        # The holder must open the clipboard WITH a window, as real apps do: OpenClipboard(NULL) in
        # another process does not block a second opener (measured 2026-12-04), so it proved nothing.
        holder = subprocess.Popen([sys.executable, "-I", "-c",
                                   "import ctypes, ctypes.wintypes as wt, time; u = ctypes.windll.user32; "
                                   "u.CreateWindowExW.restype = wt.HWND; "
                                   "u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, "
                                   "ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]; "
                                   "h = u.CreateWindowExW(0, 'STATIC', 'x', 0, 0, 0, 0, 0, wt.HWND(-3), None, None, None); "
                                   "u.OpenClipboard.argtypes = [wt.HWND]; "
                                   "assert h and u.OpenClipboard(h); print('held', flush=True); time.sleep(30)"],
                                  stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            t0 = time.monotonic()
            self.assertIs(se.set_clipboard("held by someone else"), False)
            self.assertLess(time.monotonic() - t0, 5)
        finally:
            holder.kill()
            holder.wait()
            if saved is not None:
                se.set_clipboard(saved)  # nobody holds it now: put the text back


@unittest.skipIf(se is None, "screen_explain failed to import")
class Housekeeping(Tmp):
    def test_cleanup_old_removes_only_old_recordings(self):
        root = os.path.join(self.tmp, "recordings")
        os.makedirs(root)
        old, new, other = "2020-01-01_000000", time.strftime("%Y-%m-%d_%H%M%S"), "notes-folder"
        for n in (old, new, other):
            os.makedirs(os.path.join(root, n))
        saved = dict(se.CONFIG)
        se.CONFIG.update(recordings_dir=root, keep_days=30)
        try:
            se.cleanup_old()
        finally:
            se.CONFIG.clear()
            se.CONFIG.update(saved)
        self.assertFalse(os.path.exists(os.path.join(root, old)))
        self.assertTrue(os.path.exists(os.path.join(root, new)))
        self.assertTrue(os.path.exists(os.path.join(root, other)))

    def test_cleanup_old_missing_root(self):
        saved = dict(se.CONFIG)
        se.CONFIG["recordings_dir"] = os.path.join(self.tmp, "nope")
        try:
            se.cleanup_old()
        finally:
            se.CONFIG.clear()
            se.CONFIG.update(saved)

    def test_damaged_config_json_runs_on_defaults(self):
        """A half-written or hand-edited config.json must not stop the app starting."""
        copy = os.path.join(self.tmp, "app")
        os.makedirs(copy)
        for n in os.listdir(APP):
            if n.endswith(".py") or n in ("VERSION",):
                shutil.copy2(os.path.join(APP, n), copy)
        for bad in ("{oops", "[1,2]", "", "\x00\x00", '{"hotkey": 5}'):
            with open(os.path.join(copy, "config.json"), "w", encoding="utf-8") as f:
                f.write(bad)
            r = subprocess.run([sys.executable, "-I", "-c",
                                "import sys; sys.path.insert(0, %r); import screen_explain as s; print(s.CONFIG['hotkey'], s.CONFIG['keep_days'])" % copy],
                               cwd=copy, capture_output=True, text=True, timeout=60,
                               env=dict(os.environ, PYTHONPATH=copy))
            self.assertEqual(r.returncode, 0, "config %r: %s" % (bad, r.stderr[-400:]))


@unittest.skipIf(se is None, "screen_explain failed to import")
class RecorderNoMic(Tmp):
    """Recorder with the screen, mic, mouse and capture loop all stubbed. No real recording happens."""

    def setUp(self):
        super().setUp()
        self.saved = dict(se.CONFIG)
        se.CONFIG["recordings_dir"] = os.path.join(self.tmp, "recordings")
        self.patches = {
            "ScreenVideo": se.ScreenVideo, "MacScreenVideo": getattr(se, "MacScreenVideo", None),
            "pick_input": se.pick_input, "mouse": se.mouse,
            "_capture_loop": se.Recorder._capture_loop,
        }

        class FakeVideo:
            error = None
            start_mono = None
            files = []

            def __init__(self, *a, **k):
                pass

            def stop(self):
                return 0

            def ended(self):
                return True

        class FakeListener:
            def __init__(self, **k):
                pass

            def start(self):
                pass

            def stop(self):
                pass

        class FakeMouse:
            Listener = FakeListener

        se.ScreenVideo = se.MacScreenVideo = FakeVideo
        se.mouse = FakeMouse
        se.Recorder._capture_loop = lambda self: None
        self.addCleanup(self.restore)

    def restore(self):
        se.ScreenVideo, se.MacScreenVideo = self.patches["ScreenVideo"], self.patches["MacScreenVideo"]
        se.pick_input, se.mouse = self.patches["pick_input"], self.patches["mouse"]
        se.Recorder._capture_loop = self.patches["_capture_loop"]
        se.CONFIG.clear()
        se.CONFIG.update(self.saved)

    def test_no_microphone_device(self):
        def none(name):
            raise RuntimeError("Error querying device -1")
        se.pick_input = none
        r = se.Recorder()
        r.start()
        self.assertTrue(r.active)
        self.assertTrue(r.no_mic)
        self.assertFalse(os.path.exists(os.path.join(r.dir, "audio.wav")))  # no empty header left behind
        self.assertFalse(r.mic_blocked)
        r.cancel()
        self.assertFalse(os.path.exists(r.dir))

    def test_mic_denied_when_stream_opens_then_fails(self):
        """Device found, but opening or starting the stream is refused (privacy setting, in use)."""
        se.pick_input = lambda name: (0, {"default_samplerate": 44100, "max_input_channels": 2, "name": "Fake mic"})

        def refuse(*a, **k):
            raise OSError("Error opening InputStream: Access is denied")
        orig = se.input_stream
        se.input_stream = refuse
        try:
            r = se.Recorder()
            r.start()
        finally:
            se.input_stream = orig
        self.assertTrue(r.no_mic)
        self.assertFalse(os.path.exists(os.path.join(r.dir, "audio.wav")))
        r.cancel()

    def test_stream_start_fails_after_wav_opened(self):
        se.pick_input = lambda name: (0, {"default_samplerate": 48000, "max_input_channels": 1, "name": "Fake mic"})

        class BadStream:
            def start(self):
                raise OSError("stream busy")

            def stop(self):
                pass

            def close(self):
                pass
        orig = se.input_stream
        se.input_stream = lambda *a, **k: BadStream()
        try:
            r = se.Recorder()
            r.start()
        finally:
            se.input_stream = orig
        self.assertTrue(r.no_mic)
        self.assertFalse(os.path.exists(os.path.join(r.dir, "audio.wav")))
        r.cancel()

    def test_stop_without_mic_writes_events_and_a_buildable_folder(self):
        se.pick_input = lambda name: (_ for _ in ()).throw(RuntimeError("no mic"))
        r = se.Recorder()
        r.start()
        time.sleep(0.3)
        d = r.stop()
        with open(os.path.join(d, "events.json"), encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual(meta["mic"], "none")
        self.assertIn("monitors", meta)
        self.assertFalse(os.path.exists(os.path.join(d, "audio.wav")))

    def test_pause_resume_bookkeeping(self):
        se.pick_input = lambda name: (_ for _ in ()).throw(RuntimeError("no mic"))
        r = se.Recorder()
        r.start()
        r.toggle_pause()
        time.sleep(0.2)
        r.toggle_pause()
        self.assertEqual(len(r.pauses), 1)
        self.assertLess(r.active_elapsed(), r.elapsed())
        r.stop()


class MonoAudioSameAsBefore(Tmp):
    """process.mono_audio reads in blocks now; its result must equal the whole-file version it replaced."""

    @staticmethod
    def whole_file(src):
        import numpy as np
        import soundfile as sf
        data, sr = sf.read(src, dtype="float32", always_2d=True)
        if len(data) == 0:
            return None
        ch = int(np.argmax(np.sqrt((data ** 2).mean(axis=0))))
        x = data[:, ch]
        n = int(len(x) * 16000 / sr)
        return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)

    def test_matches_for_odd_lengths_rates_channels_and_block_sizes(self):
        import numpy as np
        import soundfile as sf
        import process
        rng = np.random.default_rng(7)
        saved = process.AUDIO_BLOCK
        self.addCleanup(setattr, process, "AUDIO_BLOCK", saved)
        for sr in (48000, 44100, 16000, 8000):
            for ch in (1, 2, 6):
                for frames in (0, 1, 2, 5, 100, 4097, sr + 13):
                    rec = os.path.join(self.tmp, "r%d_%d_%d" % (sr, ch, frames))
                    os.makedirs(rec)
                    src = os.path.join(rec, "audio.wav")
                    x = rng.standard_normal((frames, ch)).astype("float32") * 0.1
                    if ch > 1:
                        x[:, ch - 1] *= 3  # the loud channel is not the first
                    sf.write(src, x, sr, subtype="PCM_16")
                    want = self.whole_file(src)
                    for block in (1 << 20, 4096, 777):
                        process.AUDIO_BLOCK = block
                        got = process.mono_audio(rec)
                        label = "sr=%d ch=%d frames=%d block=%d" % (sr, ch, frames, block)
                        if want is None:
                            self.assertIsNone(got, label)
                        else:
                            self.assertEqual(got.dtype, np.float32, label)
                            self.assertEqual(len(got), len(want), label)
                            if len(want):
                                self.assertLess(float(np.abs(got - want).max()), 1e-5, label)

    def test_no_file(self):
        import process
        self.assertIsNone(process.mono_audio(self.tmp))


class LongRecordingMemory(Tmp):
    """process.mono_audio on a long recording: peak memory measured on two short synthetic recordings
    (2 and 8 minutes, 48 kHz stereo) and projected from the slope to HOURS. A multi-hour talk must stay
    under MAX_GB (the 16 kHz mono result alone is ~0.7 GB for 3 h)."""
    MAX_GB = 1.5
    HOURS = 3
    SHORT, LONG = 2, 8  # minutes

    def measure(self, minutes):
        import numpy as np
        import soundfile as sf
        rec = os.path.join(self.tmp, "rec%d" % minutes)
        os.makedirs(rec)
        sr, ch = 48000, 2
        rng = np.random.default_rng(1)
        with sf.SoundFile(os.path.join(rec, "audio.wav"), "w", samplerate=sr, channels=ch, subtype="PCM_16") as f:
            for _ in range(minutes):
                f.write((rng.standard_normal((60 * sr, ch)) * 0.05).astype("float32"))
        # measured in a child so this process's own memory doesn't count
        child = (
            "import os,sys,ctypes,ctypes.wintypes as wt\n"
            "sys.path.insert(0, %r)\n"
            "import process\n"
            "class PMC(ctypes.Structure):\n"
            "    _fields_=[('cb',wt.DWORD),('PageFaultCount',wt.DWORD),('PeakWorkingSetSize',ctypes.c_size_t),"
            "('WorkingSetSize',ctypes.c_size_t),('QuotaPeakPagedPoolUsage',ctypes.c_size_t),"
            "('QuotaPagedPoolUsage',ctypes.c_size_t),('QuotaPeakNonPagedPoolUsage',ctypes.c_size_t),"
            "('QuotaNonPagedPoolUsage',ctypes.c_size_t),('PagefileUsage',ctypes.c_size_t),"
            "('PeakPagefileUsage',ctypes.c_size_t)]\n"
            "def peak():\n"
            "    p=PMC(); p.cb=ctypes.sizeof(p)\n"
            "    ctypes.windll.kernel32.GetCurrentProcess.restype=ctypes.c_void_p\n"
            "    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[ctypes.c_void_p,ctypes.POINTER(PMC),wt.DWORD]\n"
            "    ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(p),p.cb)\n"
            "    return p.PeakWorkingSetSize\n"
            "base=peak()\n"
            "a=process.mono_audio(%r)\n"
            "print(peak()-base, len(a))\n"
        ) % (APP, rec)
        r = subprocess.run([sys.executable, "-I", "-c", child], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return int(r.stdout.split()[0])

    @unittest.skipUnless(os.name == "nt", "Windows-only memory probe")
    def test_mono_audio_memory_scales_sanely(self):
        p1, p2 = self.measure(self.SHORT), self.measure(self.LONG)
        slope = (p2 - p1) / (self.LONG - self.SHORT)  # bytes per recorded minute
        projected = (p2 + slope * (self.HOURS * 60 - self.LONG)) / 1e9
        self.assertLess(projected, self.MAX_GB,
                        "mono_audio peaks at %.0f MB (%d min) and %.0f MB (%d min) of 48 kHz stereo: %.0f MB per minute, "
                        "projecting to %.1f GB for %d h (limit %.1f GB)"
                        % (p1 / 1e6, self.SHORT, p2 / 1e6, self.LONG, slope / 1e6, projected, self.HOURS, self.MAX_GB))


class SpeechInPieces(unittest.TestCase):
    """process.transcribe: a long voice track goes through the speech model in pieces. Joined, the
    words must equal what one pass over the whole track gives: none lost, none doubled, times right.
    A stand-in model "hears" a word wherever the signal is loud (found sample by sample, so where a
    piece starts can't change what it hears), which lets this run without the real speech model."""
    SR = 16000

    @staticmethod
    def track(seed, seconds, word=0.4, gap=0.6, long_pause_every=7, long_pause=1.2):
        """Noise bursts (words) separated by gaps; every few words a longer pause."""
        import numpy as np
        rng = np.random.default_rng(seed)
        sr, parts, t, k = SpeechInPieces.SR, [], 0.0, 0
        while t < seconds:
            n = int(word * sr * (0.6 + 0.8 * rng.random()))
            parts.append((rng.standard_normal(n) * 0.2).astype("float32"))
            k += 1
            g = long_pause if k % long_pause_every == 0 else gap
            m = int(g * sr)
            parts.append((rng.standard_normal(m) * 0.0005).astype("float32"))  # room noise
            t += (n + m) / sr
        return np.concatenate(parts)

    class Heard:
        """A model with the faster-whisper interface that returns one word per loud burst."""
        def __init__(self, calls=None):
            self.calls = calls if calls is not None else []

        def transcribe(self, audio, **kw):
            import numpy as np
            self.calls.append(len(audio))
            loud = np.flatnonzero(np.abs(audio) > 0.02)
            words = []
            if len(loud):
                cuts = np.flatnonzero(np.diff(loud) > 0.1 * SpeechInPieces.SR)  # bursts: >0.1 s apart
                starts = np.concatenate(([loud[0]], loud[cuts + 1]))
                ends = np.concatenate((loud[cuts], [loud[-1]]))
                words = [types.SimpleNamespace(start=s / SpeechInPieces.SR, end=e / SpeechInPieces.SR, word=" w")
                         for s, e in zip(starts, ends)]
            return [types.SimpleNamespace(words=words)], None

    def words(self, audio, chunk, cancel=None):
        import process
        saved = process.CHUNK_SECONDS
        process.CHUNK_SECONDS = chunk
        try:
            idx = next(i for i, m in enumerate(process.MODELS) if m[1] == "cpu")
            model = self.Heard()
            words, _ = process.transcribe(audio, model, idx, fallback=False, cancel=cancel)
            return words, model.calls
        finally:
            process.CHUNK_SECONDS = saved

    def assertSameWords(self, got, want, label):
        self.assertEqual(len(got), len(want), "%s: %d words, whole pass %d" % (label, len(got), len(want)))
        for g, w in zip(got, want):
            self.assertAlmostEqual(g["start"], w["start"], places=3, msg=label)
            self.assertAlmostEqual(g["end"], w["end"], places=3, msg=label)

    def test_short_track_is_one_piece_untouched(self):
        import numpy as np
        import process
        a = self.track(1, 120)
        self.assertEqual(len(process.chunk_plan(a, 300)), 1)
        self.assertEqual(len(process.chunk_plan(a, 0)), 1)
        self.assertEqual(len(process.chunk_plan(np.zeros(0, "float32"), 300)), 1)
        got, calls = self.words(a, 300)
        self.assertEqual(calls, [len(a)])  # the model saw the whole array, as before

    def test_cuts_land_in_pauses_and_pieces_tile_the_track(self):
        import process
        a = self.track(2, 400)
        plan = process.chunk_plan(a, 60)
        self.assertGreater(len(plan), 3)
        self.assertEqual(plan[0]["a"], 0)
        self.assertEqual(plan[-1]["b"], len(a))
        for prev, p in zip(plan, plan[1:]):
            self.assertEqual(p["a"], prev["b"])
            self.assertFalse(p["overlap"])
            self.assertLess(float(abs(a[p["cut"] - 800:p["cut"] + 800]).max()), 0.01, "cut inside a word")
        for p in plan:
            self.assertLess((p["b"] - p["a"]) / self.SR, 1.5 * 60 + 1)

    def test_joined_equals_one_pass_with_pauses(self):
        a = self.track(3, 400)
        whole, _ = self.words(a, 0)
        self.assertGreater(len(whole), 300)
        for chunk in (60, 45, 37.5):
            got, calls = self.words(a, chunk)
            self.assertGreater(len(calls), 3)
            self.assertSameWords(got, whole, "chunk=%s" % chunk)

    def test_joined_equals_one_pass_when_there_is_no_pause_to_cut_in(self):
        """Words 0.1 s apart all the way: every cut falls mid-run, the pieces overlap, the seam is put
        in a gap both transcripts agree on."""
        import process
        a = self.track(4, 300, word=0.4, gap=0.1, long_pause_every=10 ** 9)
        plan = process.chunk_plan(a, 60)
        self.assertTrue(any(p["overlap"] for p in plan))
        whole, _ = self.words(a, 0)
        got, calls = self.words(a, 60)
        self.assertGreater(len(calls), 3)
        self.assertSameWords(got, whole, "overlapped cuts")

    def test_mixed_pauses_and_runs(self):
        a1, a2 = self.track(5, 150), self.track(6, 150, gap=0.1, long_pause_every=10 ** 9)
        a3 = self.track(7, 150)
        import numpy as np
        a = np.concatenate([a1, a2, a3])
        whole, _ = self.words(a, 0)
        got, _ = self.words(a, 50)
        self.assertSameWords(got, whole, "mixed")

    def test_times_are_in_the_tracks_own_timeline_and_ordered(self):
        a = self.track(8, 400)
        got, _ = self.words(a, 60)
        self.assertEqual([w["start"] for w in got], sorted(w["start"] for w in got))
        self.assertLess(got[-1]["end"], len(a) / self.SR + 0.01)
        self.assertGreater(got[-1]["start"], len(a) / self.SR - 20)  # the last piece's words are not left at 0

    def test_silent_and_noise_only_tracks(self):
        import numpy as np
        for a in (np.zeros(16000 * 700, "float32"), (np.random.default_rng(1).standard_normal(16000 * 700) * 0.001).astype("float32")):
            got, calls = self.words(a, 100)
            self.assertEqual(got, [])
            self.assertGreater(len(calls), 3)

    def test_cancelled_between_pieces(self):
        import process
        a = self.track(9, 400)
        ev = threading.Event()
        ev.set()
        with self.assertRaises(process.Cancelled):
            self.words(a, 60, cancel=ev)

    def test_a_failing_piece_fails_the_whole_pass(self):
        """As before: an error anywhere falls back to the next model, never a transcript with a hole."""
        import process
        a = self.track(10, 400)
        model = self.Heard()
        real = model.transcribe
        state = {"n": 0}

        def flaky(audio, **kw):
            state["n"] += 1
            if state["n"] == 3:
                raise RuntimeError("out of memory")
            return real(audio, **kw)
        model.transcribe = flaky
        idx = next(i for i, m in enumerate(process.MODELS) if m[1] == "cpu")
        saved = process.CHUNK_SECONDS
        process.CHUNK_SECONDS = 60
        self.addCleanup(setattr, process, "CHUNK_SECONDS", saved)
        with self.assertRaises(RuntimeError):
            process.transcribe(a, model, idx, fallback=False)

    def test_apply_cuts_without_cuts_is_the_same_audio(self):
        import numpy as np
        import process
        a = self.track(11, 30)
        meta = {"frames": [], "clicks": [], "track": [], "duration": len(a) / self.SR}
        _, out = process.apply_cuts(meta, a, [(0.0, len(a) / self.SR)])
        self.assertTrue(np.array_equal(out, a))
        _, out = process.apply_cuts(meta, a, [(0.0, 10.0), (20.0, 30.0)])
        self.assertTrue(np.array_equal(out, np.concatenate([a[:160000], a[320000:480000]])))


if __name__ == "__main__":
    unittest.main()
