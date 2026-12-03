r"""Measure the speech step alone: peak memory, time and the word list, for one audio file and one model.

    venv\Scripts\python.exe -I tools\review\speech_bench.py --wav <audio.wav | recording dir> --model large|small
        [--app <dir>] [--chunk <seconds>] [--words <out.json>] [--repeat N] [--shift S]

--app       the code to import process.py from (default: this checkout). Use tools\review\old_app.py to make
            a copy of an OLDER revision and measure that, for a true before/after.
--chunk     sets process.CHUNK_SECONDS (0 = one piece, as before pieces existed). Ignored by old code.
--repeat N  plays the file N times back to back (a synthetic long recording from short ones; the file is
            read from disk, never written to).
--shift S   silence before the audio; only moves the 30 s windows (words are shifted back), a control for
            "how much does a transcript change when nothing but the windows change".
--words     where to save the word list ([{start, end, word}]) to diff transcripts with compare_words.py.
Prints one JSON line: seconds for mono_audio / model load / transcription, working set (MB) before transcribing (audio + model
loaded), the highest seen while transcribing, the growth, the process's overall peak, the number of pieces and words.
Never opens the mic or the screen; only reads the wav it is given.
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import threading
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass


class PMC(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


def _info():
    p = PMC()
    p.cb = ctypes.sizeof(p)
    k32, ps = ctypes.windll.kernel32, ctypes.windll.psapi
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    ps.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PMC), wt.DWORD]
    ps.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(p), p.cb)
    return p


def peak_mb():
    return _info().PeakWorkingSetSize / 1e6


def now_mb():
    return _info().WorkingSetSize / 1e6


class Sampler(threading.Thread):
    """The highest working set seen (sampled every 20 ms) while transcribing, so the growth from
    transcribing shows even when loading the model had peaked higher."""
    def __init__(self):
        super().__init__(daemon=True)
        self.top, self.stop_flag = 0.0, threading.Event()

    def run(self):
        while not self.stop_flag.is_set():
            self.top = max(self.top, now_mb())
            time.sleep(0.02)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", required=True)
    ap.add_argument("--model", choices=("large", "small"), required=True)
    ap.add_argument("--app", default=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    ap.add_argument("--chunk", type=float)
    ap.add_argument("--words")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--shift", type=float, default=0.0,
                    help="put this many seconds of silence before the audio (words are moved back again): "
                         "measures how much a transcript changes when only the 30 s windows move")
    a = ap.parse_args()
    sys.path.insert(0, os.path.abspath(a.app))
    import numpy as np
    import process

    if a.chunk is not None and hasattr(process, "CHUNK_SECONDS"):
        process.CHUNK_SECONDS = a.chunk
    rec = a.wav if os.path.isdir(a.wav) else os.path.dirname(a.wav)
    t = time.monotonic()
    audio = process.mono_audio(rec)
    if a.repeat > 1:
        audio = np.tile(audio, a.repeat)
    if a.shift:
        audio = np.concatenate([np.zeros(int(a.shift * 16000), np.float32), audio])
    t_audio = time.monotonic() - t
    want = "cuda" if a.model == "large" else "cpu"
    idx = next(i for i, m in enumerate(process.MODELS) if m[1] == want)
    t = time.monotonic()
    kw = {"cpu_threads": 4} if want == "cpu" else {}
    model = process.whisper_model(*process.MODELS[idx], download=False, **kw)
    t_load = time.monotonic() - t
    base = now_mb()
    sampler = Sampler()
    sampler.start()
    pieces = len(process.chunk_plan(audio)) if hasattr(process, "chunk_plan") else 1
    t = time.monotonic()
    words, used = process.transcribe(audio, model, idx, fallback=False)
    t_tr = time.monotonic() - t
    sampler.stop_flag.set()
    end = max(sampler.top, now_mb())
    if a.shift:
        words = [dict(w, start=w["start"] - a.shift, end=w["end"] - a.shift) for w in words]
    if a.words:
        with open(a.words, "w", encoding="utf-8") as f:
            json.dump(words, f)
    print(json.dumps({"model": used, "audio_min": round(len(audio) / 16000 / 60, 2), "pieces": pieces,
                      "t_audio_s": round(t_audio, 1), "t_load_s": round(t_load, 1), "t_transcribe_s": round(t_tr, 1),
                      "ws_before_mb": round(base), "ws_peak_transcribing_mb": round(end),
                      "growth_mb": round(end - base), "process_peak_mb": round(peak_mb()), "words": len(words)}))


if __name__ == "__main__":
    main()
