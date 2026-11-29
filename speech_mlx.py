"""Whisper large-v3-turbo on a Mac's GPU (Apple Silicon, MLX). Returns the same word list as the
faster-whisper models in process.py. Adapted from Mahon's Lookhere v2 (engine/lookhere_engine/speech_mlx.py).
"""
import platform
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path

import numpy as np

import paths

REPO = "mlx-community/whisper-large-v3-turbo"  # about 1.6 GB, fetched once into the Hugging Face cache
CACHE_NAME = "mlx-community--whisper-large-v3-turbo"
FILES = ("weights.safetensors", "weights.npz")  # either one = the model finished downloading
# MLX streams belong to the thread that made them: load and transcribe on one thread.
WORKER = ThreadPoolExecutor(1, thread_name_prefix="whisper-metal")


def available():
    """True on an Apple Silicon Mac with MLX installed and Metal working."""
    if not paths.MAC or platform.machine() != "arm64":
        return False
    try:
        import mlx.core as mx
        import_module("mlx_whisper")
        return bool(mx.metal.is_available())
    except Exception:
        return False


class MetalWhisper:
    def __init__(self, download=False):
        WORKER.submit(self._load, download).result()

    def _load(self, download):
        import mlx.core as mx
        from huggingface_hub import snapshot_download
        self.mx = mx
        self.whisper = import_module("mlx_whisper.transcribe")
        allow = ["config.json", "weights.safetensors", "weights.npz"]
        try:
            self.path = snapshot_download(REPO, local_files_only=True, allow_patterns=allow)
            if not (Path(self.path, "config.json").is_file()
                    and any(Path(self.path, n).is_file() for n in allow[1:])):
                raise FileNotFoundError("incomplete Whisper model cache")
        except Exception:
            if not download:
                raise
            self.path = snapshot_download(REPO, allow_patterns=allow)
        with mx.stream(mx.gpu):
            model = self.whisper.ModelHolder.get_model(self.path, mx.float16)
            mx.eval(model.parameters())

    def words(self, audio, vocab=None):
        return WORKER.submit(self._words, audio, vocab).result()

    def _words(self, audio, vocab):
        from faster_whisper.vad import get_speech_timestamps
        speech = get_speech_timestamps(audio)
        if not speech:
            return []
        said = sum(s["end"] - s["start"] for s in speech) / 16000
        clip = [speech[0]["start"] / 16000, speech[-1]["end"] / 16000]  # skip leading/trailing silence
        with self.mx.stream(self.mx.gpu):
            result = self.whisper.transcribe(
                np.ascontiguousarray(audio), path_or_hf_repo=self.path, language="en", fp16=True,
                word_timestamps=True, condition_on_previous_text=False, clip_timestamps=clip,
                # a sliver of speech can echo the prompt back: hear it plain
                initial_prompt=vocab if (vocab and said >= 1.5) else None)
        return [{"start": w["start"], "end": w["end"], "word": w["word"].strip()}
                for seg in result["segments"] for w in seg.get("words", []) if w["word"].strip()]
