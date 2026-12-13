import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

from .speech import prepare_audio, require_cuda


MODEL_REPO = "sulabhkatiyar/indicconformer-120m-onnx"
MODEL_REVISION = "16f1697"
CUDA_PROVIDER = "CUDAExecutionProvider"
ROOT = Path(__file__).resolve().parents[1]


class TeluguConformer:
    def __init__(self, cache=None):
        self.cache = cache or Path(os.getenv("INDIC_ASR_CACHE") or ROOT / "models" / "indicconformer")
        self.session = None
        self.mel_filters = None
        self.window = None

    def release(self):
        self.session = None
        self.mel_filters = None
        self.window = None

    def load(self):
        require_cuda()
        runtime = str(self.cache / "runtime")
        if runtime not in sys.path:
            sys.path.insert(0, runtime)
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise RuntimeError("Install ONNX Runtime CUDA using the setup steps in README.md.") from exc
        if CUDA_PROVIDER not in ort.get_available_providers():
            raise RuntimeError("Install ONNX Runtime CUDA using the setup steps in README.md, then reopen the app.")
        ort.preload_dlls()

        from huggingface_hub import hf_hub_download

        def download(filename):
            cached = self.cache / "te" / filename
            if cached.is_file():
                return cached
            return Path(hf_hub_download(MODEL_REPO, f"te/{filename}", revision=MODEL_REVISION,
                                        local_dir=self.cache))

        self.vocab = json.loads(download("vocab.json").read_text(encoding="utf-8"))
        session = ort.InferenceSession(str(download("model.onnx")), providers=[(CUDA_PROVIDER, {
            "arena_extend_strategy": "kSameAsRequested",
            "cudnn_conv_algo_search": "HEURISTIC",
            "cudnn_conv_use_max_workspace": "0",
        })])
        if session.get_providers()[0] != CUDA_PROVIDER:
            raise RuntimeError("IndicConformer could not initialize CUDA. Check the ONNX Runtime and NVIDIA DLL errors.")
        session.disable_fallback()
        self.session = session

    def features(self, samples):
        torch = require_cuda()
        if self.mel_filters is None:
            from librosa.filters import mel

            self.mel_filters = torch.as_tensor(mel(sr=16000, n_fft=512, n_mels=80, fmin=0,
                                                   fmax=8000, norm="slaney"), device="cuda")
            self.window = torch.hann_window(400, device="cuda")
        with torch.inference_mode():
            audio = torch.from_numpy(samples).to("cuda")
            emphasized = torch.cat((audio[:1], audio[1:] - 0.97 * audio[:-1]))
            spectrum = torch.stft(emphasized, n_fft=512, hop_length=160, win_length=400,
                                  window=self.window, pad_mode="constant", return_complex=True)
            log_mel = torch.log(self.mel_filters @ spectrum.abs().square() + 2 ** -24)
            normalized = (log_mel - log_mel.mean(dim=1, keepdim=True)) / (log_mel.std(dim=1, keepdim=True) + 1e-5)
            return normalized.unsqueeze(0).contiguous()

    def transcribe(self, samples, rate):
        samples = prepare_audio(samples, rate)
        if samples is None:
            return ""
        if self.session is None:
            self.load()

        features = self.features(samples)
        require_cuda().cuda.synchronize()
        bindings = self.session.io_binding()
        bindings.bind_input("audio_signal", "cuda", 0, np.float32, tuple(features.shape), features.data_ptr())
        bindings.bind_cpu_input("length", np.array([features.shape[-1]], dtype=np.int64))
        bindings.bind_output(self.session.get_outputs()[0].name)
        self.session.run_with_iobinding(bindings)
        logits = bindings.copy_outputs_to_cpu()[0]
        return decode_ctc(logits, self.vocab)


def decode_ctc(logits, vocab):
    if logits.ndim != 3 or logits.shape[0] != 1 or logits.shape[-1] != len(vocab) + 1:
        raise RuntimeError("IndicConformer output shape does not match the Telugu vocabulary.")
    tokens = []
    previous = None
    blank = len(vocab)
    for index in np.argmax(logits[0], axis=-1):
        if index != previous and index != blank:
            tokens.append(vocab[index])
        previous = index
    return "".join(tokens).replace("▁", " ").strip()


def main():
    import soundfile as sf
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")

    parser = argparse.ArgumentParser(description="Transcribe a Telugu WAV on the NVIDIA GPU.")
    parser.add_argument("wav", type=Path)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    samples, rate = sf.read(args.wav, dtype="float32", always_2d=True)
    recognizer = TeluguConformer()
    recognizer.load()
    text = recognizer.transcribe(samples.mean(axis=1), rate)
    print(f"Backend: {recognizer.session.get_providers()[0]}")
    if not text:
        parser.exit(1, "No speech transcribed from this sample. Try a clear Telugu WAV.\n")
    print(f"Transcript: {text}")


if __name__ == "__main__":
    main()
