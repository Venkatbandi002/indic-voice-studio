import math
import tempfile
import winsound
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly


class Recorder:
    def __init__(self):
        self.stream = None

    def start(self):
        import sounddevice as sd

        device = sd.query_devices(kind="input")
        self.rate = int(device["default_samplerate"])
        self.frames = []
        self.overflowed = False
        self.stream = sd.InputStream(samplerate=self.rate, channels=1, dtype="float32", callback=self.capture)
        try:
            self.stream.start()
        except Exception:
            self.stream.close()
            self.stream = None
            raise

    def capture(self, data, frames, time, status):
        self.overflowed |= status.input_overflow
        self.frames.append(data[:, 0].copy())

    def stop(self):
        stream, self.stream = self.stream, None
        try:
            stream.stop()
        finally:
            stream.close()
        if self.overflowed:
            raise RuntimeError("The microphone dropped audio. Record this turn again.")
        samples = np.concatenate(self.frames) if self.frames else np.empty(0, dtype=np.float32)
        self.frames.clear()
        return samples, self.rate


def prepare_audio(samples, rate):
    if len(samples) < rate / 4 or float(np.sqrt(np.mean(samples ** 2))) < 0.001:
        return None
    if rate != 16000:
        divisor = math.gcd(rate, 16000)
        samples = resample_poly(samples, 16000 // divisor, rate // divisor)
    return np.asarray(samples, dtype=np.float32)


class Speaker:
    def __init__(self):
        self.engine = None

    def release(self):
        self.engine = None

    def speak(self, text, voice):
        import soundfile as sf

        reference, transcript = voice
        if not reference.is_file():
            raise RuntimeError(f"Could not find the IndicF5 voice reference at {reference}.")
        torch = require_cuda()
        if self.engine is None:
            from transformers import AutoModel

            self.engine = AutoModel.from_pretrained(
                "ai4bharat/IndicF5", revision="fb652a96e508091045890dae5bb99fe511facbcf",
                trust_remote_code=True,
            ).to("cuda").eval()
        with tempfile.TemporaryDirectory(prefix="indic_reply_") as folder:
            wav = Path(folder) / "reply.wav"
            with torch.inference_mode():
                audio = np.asarray(self.engine(" ".join(text.split()), ref_audio_path=str(reference), ref_text=transcript))
            if not audio.size:
                raise RuntimeError("IndicF5 returned no audio.")
            if np.issubdtype(audio.dtype, np.signedinteger):
                audio = audio.astype(np.float32) / (np.iinfo(audio.dtype).max + 1)
            sf.write(wav, np.asarray(audio, dtype=np.float32), 24000, subtype="PCM_16")
            winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_NODEFAULT)


def require_cuda():
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable. Check the NVIDIA driver and the Indic environment's CUDA PyTorch.")
    return torch


def retry_cuda_memory(operation, release_models):
    try:
        return operation()
    except Exception as exc:
        message = str(exc).lower()
        if not any(token in message for token in ("out of memory", "cublas_status_alloc_failed", "failed to allocate memory")):
            raise
    # Retry outside the exception handler so the failed call's tensors can be released.
    release_models()
    require_cuda().cuda.empty_cache()
    return operation()
