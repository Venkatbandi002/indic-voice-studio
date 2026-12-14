import argparse
import os
from pathlib import Path

from dotenv import load_dotenv


def main():
    parser = argparse.ArgumentParser(description="Start Indic Voice Studio.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--desktop", action="store_true", help="Open the desktop WebView2 window (default).")
    mode.add_argument("--browser", action="store_true", help="Open the studio in the default browser.")
    mode.add_argument("--tkinter", action="store_true", help="Open the legacy Tkinter workspace.")
    mode.add_argument("--no-browser", action="store_true", help="Print the local web address without opening a window.")
    args = parser.parse_args()
    root_dir = Path(__file__).resolve().parents[1]
    load_dotenv(root_dir / ".env")
    os.environ.setdefault("HF_HOME", str(root_dir / "models" / "huggingface"))
    os.environ.setdefault("TORCH_COMPILE_DISABLE", "1")
    os.environ.setdefault("NUMBA_CACHE_DIR", str(root_dir / "models" / "numba"))

    if not args.tkinter:
        from .web import run

        run(root_dir / "data", open_browser=not args.no_browser, desktop=not (args.browser or args.no_browser))
        return

    import tkinter as tk
    from ctypes import windll

    from .app import VoiceStudio

    windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    VoiceStudio(root, root_dir / "data", os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    root.mainloop()


if __name__ == "__main__":
    main()
