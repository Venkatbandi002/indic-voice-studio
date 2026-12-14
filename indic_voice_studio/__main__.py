import os
import tkinter as tk
from ctypes import windll
from pathlib import Path

from dotenv import load_dotenv


def main():
    root_dir = Path(__file__).resolve().parents[1]
    load_dotenv(root_dir / ".env")
    os.environ.setdefault("HF_HOME", str(root_dir / "models" / "huggingface"))
    os.environ.setdefault("TORCH_COMPILE_DISABLE", "1")
    os.environ.setdefault("NUMBA_CACHE_DIR", str(root_dir / "models" / "numba"))

    from .app import VoiceStudio

    windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    VoiceStudio(root, root_dir / "data", os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    root.mainloop()


if __name__ == "__main__":
    main()
