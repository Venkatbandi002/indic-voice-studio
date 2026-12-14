import os
import queue
import shutil
import tempfile
import threading
import tkinter as tk
from ctypes import byref, c_int, sizeof, windll, wintypes
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk
from uuid import uuid4

import soundfile as sf

from .conversation import Conversation, Gemini, History
from .indic_asr import TeluguConformer
from .speech import (TTS_RATE, TTS_REVISION, Recorder, Speaker, export_wav, play_audio,
                     play_wav, retry_cuda_memory)
from .templates import Templates
from .voices import VoicePresets
from .waveform import Waveform


BACKGROUND = "#0c111b"
PANEL = "#151e2c"
INSET = "#101724"
TEXT = "#eef5ff"
MUTED = "#aabacf"
GREEN = "#80e4cb"
BORDER = "#2e4057"


def style_ui(root):
    root.configure(bg=BACKGROUND)
    style = ttk.Style(root)
    style.theme_use("clam")
    ui_font = "Segoe UI Variable" if "Segoe UI Variable" in font.families(root) else "Segoe UI"
    style.configure(".", font=(ui_font, 10), background=BACKGROUND, foreground=TEXT)
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("Panel.TLabel", background=PANEL)
    style.configure("Caption.TLabel", background=PANEL, foreground=MUTED)
    style.configure("Section.TLabel", background=PANEL, font=(ui_font, 12, "bold"))
    style.configure("Title.TLabel", font=(ui_font, 27, "bold"))
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Status.TLabel", foreground=GREEN)
    style.configure("TButton", background=BORDER, foreground=TEXT, borderwidth=0, padding=(11, 8))
    style.map("TButton", background=[("disabled", PANEL), ("active", "#3e5874")],
              foreground=[("disabled", "#7a8fa8")])
    style.configure("Primary.TButton", background=GREEN, foreground=BACKGROUND,
                    padding=(17, 10), font=(ui_font, 11, "bold"))
    style.map("Primary.TButton", background=[("disabled", PANEL), ("active", "#aff5e3")])
    style.configure("TNotebook", background=BACKGROUND, bordercolor=BACKGROUND, lightcolor=BACKGROUND,
                    darkcolor=BACKGROUND, borderwidth=0, tabmargins=(0, 0, 0, 5))
    style.layout("Workspace.TNotebook.Tab", [])
    style.configure("Nav.TButton", background=BACKGROUND, foreground=MUTED,
                    padding=(17, 9), font=(ui_font, 11, "bold"))
    style.configure("Active.Nav.TButton", background=PANEL, foreground=GREEN)
    style.configure("Meter.Horizontal.TProgressbar", background=GREEN, troughcolor=INSET, bordercolor=BORDER)
    style.configure("Clip.Horizontal.TProgressbar", background="#ff8d9a", troughcolor=INSET, bordercolor=BORDER)
    style.configure("TCombobox", fieldbackground=INSET, bordercolor=BORDER, lightcolor=INSET,
                    darkcolor=INSET, arrowcolor=TEXT, padding=6, arrowsize=15)
    style.map("TCombobox", fieldbackground=[("readonly", INSET)], foreground=[("readonly", TEXT)],
              bordercolor=[("focus", GREEN)])
    style.configure("TEntry", fieldbackground=INSET, bordercolor=BORDER, lightcolor=INSET, darkcolor=INSET,
                    padding=6, insertcolor=TEXT)
    style.map("TEntry", bordercolor=[("focus", GREEN)])
    style.configure("Vertical.TScrollbar", background=BORDER, troughcolor=INSET, bordercolor=INSET,
                    lightcolor=INSET, darkcolor=INSET, arrowcolor=MUTED, borderwidth=0, arrowsize=11)
    style.map("Vertical.TScrollbar", background=[("active", "#4b6482")])
    root.option_add("*TCombobox*Listbox.background", INSET)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", BORDER)


def dark_title_bar(window):
    ancestor = windll.user32.GetAncestor
    ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    ancestor.restype = wintypes.HWND
    hwnd = ancestor(window.winfo_id(), 2)
    enabled = c_int(1)
    windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, byref(enabled), sizeof(enabled))


def text_box(parent, **kwargs):
    return tk.Text(parent, background=INSET, foreground=TEXT, insertbackground=GREEN,
                   selectbackground="#35574d", highlightthickness=0, relief="flat", wrap="word",
                   font=("Nirmala UI", 12), padx=13, pady=11, **kwargs)


class VoiceStudio:
    def __init__(self, root, data, gemini_model):
        self.root = root
        self.history = History(data / "conversations.sqlite3")
        self.templates = Templates(data / "templates")
        self.voice_file = data / "voice.json"
        self.voices = VoicePresets(self.voice_file)
        self.reference_editor = None
        self.conversation = Conversation(self.history, Gemini(gemini_model))
        self.recognizer = TeluguConformer()
        self.recorder = Recorder()
        self.speaker = Speaker()
        self.events = queue.Queue()
        self.model_lock = threading.Lock()
        self.timer = None
        self.state = "idle"
        self.last_reply = ""
        self.prompt_name = tk.StringVar()
        self.session_name = tk.StringVar()
        self.status = tk.StringVar()
        self.voice_name = tk.StringVar()
        self.voice_preset = tk.StringVar()
        self.studio_status = tk.StringVar(value="Choose a voice preset and enter the text you want to hear.")
        self.take_label = tk.StringVar(value="No audio generated yet")
        self.studio_audio = None

        root.title("Indic Voice Studio")
        root.geometry("1140x780")
        root.minsize(850, 640)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style_ui(root)
        root.bind("<Map>", lambda event: dark_title_bar(root) if event.widget is root else None)
        self.build_layout()
        self.refresh_templates()
        self.update_voice_label()
        root.after(75, self.poll)
        root.after(500, self.warm_voice)

    def build_layout(self):
        shell = ttk.Frame(self.root, padding=(24, 18, 24, 22))
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(1, weight=1)
        shell.rowconfigure(1, weight=1)

        header = ttk.Frame(shell)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 17))
        ttk.Label(header, text="Indic Voice Studio", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="Telugu speech · Local CUDA inference", style="Muted.TLabel").pack(side="right", pady=(10, 0))

        sidebar = ttk.Frame(shell, style="Panel.TFrame", padding=16, width=265)
        sidebar.grid(row=1, column=0, sticky="ns", padx=(0, 16))
        sidebar.grid_propagate(False)
        sidebar.columnconfigure(0, weight=1)
        chat_controls = ttk.Frame(sidebar, style="Panel.TFrame")
        chat_controls.grid(row=5, sticky="ew")
        chat_controls.columnconfigure(0, weight=1)
        ttk.Separator(chat_controls).grid(row=0, sticky="ew", pady=(16, 16))
        ttk.Label(chat_controls, text="Prompt template", style="Section.TLabel").grid(row=1, sticky="w")
        self.prompt_picker = ttk.Combobox(chat_controls, textvariable=self.prompt_name, state="readonly", width=20)
        self.prompt_picker.grid(row=2, sticky="ew", pady=(7, 7))
        self.prompt_picker.bind("<<ComboboxSelected>>", self.refresh_sessions)
        prompt_actions = ttk.Frame(chat_controls, style="Panel.TFrame")
        prompt_actions.grid(row=3, sticky="ew")
        self.new_prompt = ttk.Button(prompt_actions, text="New prompt", command=self.prompt_editor)
        self.new_prompt.pack(side="left", padx=(0, 6))
        self.edit_prompt = ttk.Button(prompt_actions, command=lambda: self.prompt_editor(self.template))
        self.edit_prompt.pack(side="left")

        ttk.Label(chat_controls, text="Conversations", style="Section.TLabel").grid(row=4, sticky="w", pady=(16, 0))
        self.session_picker = ttk.Combobox(chat_controls, textvariable=self.session_name, state="readonly", width=20)
        self.session_picker.grid(row=5, sticky="ew", pady=(7, 7))
        self.session_picker.bind("<<ComboboxSelected>>", self.show_history)
        session_actions = ttk.Frame(chat_controls, style="Panel.TFrame")
        session_actions.grid(row=6, sticky="ew")
        self.new_session_button = ttk.Button(session_actions, text="New chat", command=self.new_session)
        self.new_session_button.pack(side="left", padx=(0, 6))
        self.clear_button = ttk.Button(session_actions, text="Delete chat", command=self.clear_session)
        self.clear_button.pack(side="left")

        ttk.Label(sidebar, text="Voice preset", style="Section.TLabel").grid(row=0, sticky="w")
        self.voice_picker = ttk.Combobox(sidebar, textvariable=self.voice_preset, state="readonly", width=20)
        self.voice_picker.grid(row=1, sticky="ew", pady=(7, 4))
        self.voice_picker.bind("<<ComboboxSelected>>", self.select_voice)
        ttk.Label(sidebar, textvariable=self.voice_name, style="Caption.TLabel", wraplength=226).grid(row=2, sticky="w", pady=(0, 8))
        voice_actions = ttk.Frame(sidebar, style="Panel.TFrame")
        voice_actions.grid(row=3, sticky="ew")
        self.voice_button = ttk.Button(voice_actions, text="Edit voice", command=self.voice_editor)
        self.voice_button.pack(side="left", padx=(0, 6))
        self.new_voice_button = ttk.Button(voice_actions, text="New voice", command=lambda: self.voice_editor(new=True))
        self.new_voice_button.pack(side="left")

        workspace = ttk.Frame(shell)
        workspace.grid(row=1, column=1, sticky="nsew")
        navigation = ttk.Frame(workspace)
        navigation.pack(fill="x", pady=(0, 4))
        self.workspaces = ttk.Notebook(workspace, style="Workspace.TNotebook")
        self.workspaces.pack(fill="both", expand=True)
        main = ttk.Frame(self.workspaces, style="Panel.TFrame", padding=20)
        self.workspaces.add(main, text="Conversation")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)
        ttk.Label(main, text="Chat transcript", style="Section.TLabel").grid(row=0, sticky="w", pady=(0, 10))
        transcript = ttk.Frame(main, style="Panel.TFrame")
        transcript.grid(row=1, sticky="nsew")
        self.log = text_box(transcript, state="disabled", spacing1=2, spacing3=5)
        scrollbar = ttk.Scrollbar(transcript, command=self.log.yview)
        self.log.configure(yscrollcommand=scrollbar.set)
        self.log.tag_configure("You", foreground="#b4caf5", font=("Segoe UI Semibold", 10))
        self.log.tag_configure("Assistant", foreground=GREEN, font=("Segoe UI Semibold", 10))
        self.log.tag_configure("placeholder", foreground=MUTED, spacing1=8)
        scrollbar.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)

        actions = ttk.Frame(main, style="Panel.TFrame")
        actions.grid(row=2, sticky="ew", pady=(14, 7))
        self.record_button = ttk.Button(actions, style="Primary.TButton", command=self.toggle_recording)
        self.record_button.pack(side="left", padx=(0, 8))
        self.replay_button = ttk.Button(actions, text="Replay reply", command=self.replay)
        self.replay_button.pack(side="left")
        self.status_label = ttk.Label(main, textvariable=self.status, style="Caption.TLabel", wraplength=490)
        self.status_label.grid(row=3, sticky="ew")
        main.bind("<Configure>", lambda event: self.status_label.configure(wraplength=max(200, event.width - 32)))
        self.build_synthesis_workspace()
        chat_tab = ttk.Button(navigation, text="Conversation", command=lambda: self.workspaces.select(0))
        synthesis_tab = ttk.Button(navigation, text="Text to speech", command=lambda: self.workspaces.select(1))
        chat_tab.pack(side="left", padx=(0, 4))
        synthesis_tab.pack(side="left")

        def show_workspace_controls(_event):
            in_chat = self.workspaces.select() == str(main)
            chat_tab.configure(style="Active.Nav.TButton" if in_chat else "Nav.TButton")
            synthesis_tab.configure(style="Nav.TButton" if in_chat else "Active.Nav.TButton")
            if in_chat:
                chat_controls.grid()
            else:
                chat_controls.grid_remove()

        self.workspaces.bind("<<NotebookTabChanged>>", show_workspace_controls)

    def build_synthesis_workspace(self):
        panel = ttk.Frame(self.workspaces, style="Panel.TFrame", padding=20)
        self.workspaces.add(panel, text="Text to speech")
        ttk.Label(panel, text="Script", style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        editor = ttk.Frame(panel, style="Panel.TFrame")
        editor.pack(fill="both", expand=True)
        self.script = text_box(editor, height=6, undo=True)
        scrollbar = ttk.Scrollbar(editor, command=self.script.yview)
        self.script.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.script.pack(side="left", fill="both", expand=True)

        output = ttk.Frame(panel, style="Panel.TFrame")
        output.pack(fill="x", pady=(18, 8))
        ttk.Label(output, text="Generated audio", style="Section.TLabel").pack(side="left")
        ttk.Label(output, textvariable=self.take_label, style="Caption.TLabel").pack(side="right")
        self.take_waveform = Waveform(panel, height=105)
        self.take_waveform.pack(fill="x")
        actions = ttk.Frame(panel, style="Panel.TFrame")
        actions.pack(fill="x", pady=(14, 8))
        self.generate_button = ttk.Button(actions, text="Generate speech", style="Primary.TButton",
                                          command=self.generate_script)
        self.generate_button.pack(side="left", padx=(0, 8))
        self.play_take_button = ttk.Button(actions, text="Play audio", command=self.play_take)
        self.play_take_button.pack(side="left", padx=(0, 8))
        self.export_button = ttk.Button(actions, text="Export WAV", command=self.export_take)
        self.export_button.pack(side="left")
        studio_status = ttk.Label(panel, textvariable=self.studio_status, style="Caption.TLabel", wraplength=590)
        studio_status.pack(fill="x")
        panel.bind("<Configure>", lambda event: studio_status.configure(wraplength=max(200, event.width - 40)))

    @property
    def template(self):
        return self.template_choices[self.prompt_name.get()]

    @property
    def session(self):
        return self.sessions[self.session_name.get()]

    def refresh_templates(self, selected="assistant", session=None):
        self.template_choices = {item.title: item for item in self.templates.list()}
        self.prompt_picker.configure(values=list(self.template_choices))
        self.prompt_name.set(next(item.title for item in self.template_choices.values() if item.key == selected))
        self.refresh_sessions(selected=session)

    def refresh_sessions(self, _event=None, selected=None):
        self.edit_prompt.configure(text="Copy prompt" if self.template == self.templates.default else "Edit prompt")
        sessions = self.history.sessions(self.template.key) or [(self.history.new(self.template.key),)]
        self.sessions = {f"Conversation {session}": session for (session,) in sessions}
        self.session_picker.configure(values=list(self.sessions))
        self.session_name.set(f"Conversation {selected}" if selected else next(iter(self.sessions)))
        self.show_history()

    def new_session(self):
        self.refresh_sessions(selected=self.history.new(self.template.key))

    def clear_session(self):
        if messagebox.askyesno("Delete conversation", "Permanently delete this saved conversation?", parent=self.root):
            self.history.clear(self.session)
            self.refresh_sessions()

    def dialog(self, title):
        window = tk.Toplevel(self.root, background=BACKGROUND)
        window.title(title)
        window.geometry("560x390")
        window.minsize(440, 320)
        window.transient(self.root)
        window.grab_set()
        window.bind("<Map>", lambda event: dark_title_bar(window) if event.widget is window else None)
        window.bind("<Escape>", lambda _event: window.destroy())
        body = ttk.Frame(window, padding=18)
        body.pack(fill="both", expand=True)
        return window, body

    def prompt_editor(self, template=None):
        default = template and template.key == self.templates.default.key
        title = f"{template.title} copy" if default else template.title if template else ""
        dialog_title = "New prompt" if template is None else "Copy Assistant prompt" if default else "Edit prompt"
        window, body = self.dialog(dialog_title)
        ttk.Label(body, text="Template name").pack(anchor="w")
        name = ttk.Entry(body)
        name.insert(0, title)
        name.pack(fill="x", pady=(5, 10))
        ttk.Label(body, text="Instructions for the assistant").pack(anchor="w")
        editor = ttk.Frame(body)
        editor.pack(fill="both", expand=True, pady=(5, 12))
        instructions = text_box(editor, height=6, undo=True)
        scrollbar = ttk.Scrollbar(editor, command=instructions.yview)
        instructions.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        instructions.pack(side="left", fill="both", expand=True)
        if template:
            instructions.insert("1.0", template.prompt)

        def save():
            try:
                item = self.templates.save(name.get(), instructions.get("1.0", "end-1c"), None if default else template)
            except (ValueError, OSError) as exc:
                messagebox.showerror("Prompt template", str(exc), parent=window)
                return
            session = self.session if item.key == self.template.key else None
            self.refresh_templates(item.key, session)
            window.destroy()

        ttk.Button(body, text="Save as new template" if default else "Save template", style="Primary.TButton", command=save).pack(anchor="e")
        name.focus_set()

    @property
    def voice(self):
        return self.voices.voice

    def update_voice_label(self):
        self.voice_picker.configure(values=sorted(self.voices.items, key=str.casefold))
        self.voice_preset.set(self.voices.active)
        if self.voice:
            try:
                duration = sf.info(self.voice[0]).duration
            except (OSError, RuntimeError):
                self.voice_name.set("Reference WAV unavailable")
            else:
                self.voice_name.set(f"{duration:.1f} s reference recording")
        else:
            self.voice_name.set("Record or choose a WAV to enable speech.")

    def select_voice(self, _event=None):
        try:
            self.voices.select(self.voice_preset.get())
        except (OSError, ValueError) as exc:
            messagebox.showerror("Voice preset", str(exc), parent=self.root)
        self.update_voice_label()

    def voice_editor(self, *, new=False):
        self.reference_editor = ReferenceVoiceEditor(self, new=new)

    def warm_voice(self):
        cache = Path(os.getenv("HF_HUB_CACHE") or Path(os.getenv("HF_HOME", "")) / "hub")
        snapshot = cache / "models--ai4bharat--IndicF5" / "snapshots" / TTS_REVISION
        vocoder = cache / "models--charactr--vocos-mel-24khz"
        if self.state == "idle" and snapshot.is_dir() and vocoder.is_dir():
            threading.Thread(target=self.preload_voice, daemon=True).start()

    def preload_voice(self):
        try:
            with self.model_lock:
                self.speaker.load()
        except Exception:
            # The regular generation path reports errors and can retry after releasing GPU memory.
            pass

    def generate_script(self):
        text = self.script.get("1.0", "end-1c").strip()
        if not text:
            self.studio_status.set("Enter the script you want to generate.")
            return
        voice = self.voice
        if not voice or not voice[0].is_file():
            self.studio_status.set("Save a voice preset before generating speech.")
            self.voice_editor(new=not voice)
            return
        name = self.voices.active

        def generate():
            return name, self.model_task(lambda: self.speaker.generate(text, voice))

        self.start_studio_job(generate, "Generating speech on CUDA.", "take")

    def play_take(self):
        audio = self.studio_audio
        self.start_studio_job(lambda: play_audio(audio), "Playing generated audio.", "studio_done")

    def start_studio_job(self, operation, status, event):
        self.set_state("busy", self.status.get())
        self.studio_status.set(status)

        def run():
            try:
                result = operation()
            except Exception as exc:
                self.events.put(("studio_done", f"Audio task failed. {exc}"))
            else:
                self.events.put((event, result))

        threading.Thread(target=run, daemon=True).start()

    def export_take(self):
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".wav",
                                            initialfile="speech.wav", filetypes=[("WAV audio", "*.wav")])
        if not path:
            return
        target = Path(path)
        staging = target.with_name(f".{uuid4().hex}.tmp")
        try:
            export_wav(staging, self.studio_audio)
            os.replace(staging, target)
        except (OSError, RuntimeError, ValueError) as exc:
            self.studio_status.set(f"Could not export the WAV. {exc}")
        else:
            self.studio_status.set(f"Saved {target.name}.")
        finally:
            staging.unlink(missing_ok=True)

    def show_history(self, _event=None, status="Ready"):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.last_reply = ""
        for transcript, reply in self.history.display(self.session):
            self.add_message("You", transcript)
            self.add_message("Assistant", reply)
            self.last_reply = reply
        if not self.last_reply:
            self.log.configure(state="normal")
            self.log.insert("end", "Start a recording to begin the conversation.", "placeholder")
        self.log.configure(state="disabled")
        self.set_state("idle", self.setup_status(status))

    def setup_status(self, status):
        if not os.getenv("GEMINI_API_KEY", "").strip():
            return "Set GEMINI_API_KEY in the project's .env file, then restart."
        return status

    def add_message(self, role, message):
        self.log.configure(state="normal")
        if "placeholder" in self.log.tag_names("1.0"):
            self.log.delete("1.0", "end")
        self.log.insert("end", role + "\n", role)
        self.log.insert("end", message + "\n\n")
        self.log.configure(state="disabled")
        self.log.see("end")

    def set_state(self, state, status):
        self.state = state
        self.status.set(status)
        self.record_button.configure(text="Stop and send" if state == "recording" else "Start recording",
                                     state="disabled" if state == "busy" else "normal")
        for picker in (self.prompt_picker, self.session_picker, self.voice_picker):
            picker.configure(state="readonly" if state == "idle" else "disabled")
        for button in (self.new_prompt, self.edit_prompt, self.new_session_button, self.clear_button,
                       self.voice_button, self.new_voice_button, self.generate_button):
            button.configure(state="normal" if state == "idle" else "disabled")
        self.replay_button.configure(state="normal" if state == "idle" and self.last_reply else "disabled")
        for button in (self.play_take_button, self.export_button):
            button.configure(state="normal" if state == "idle" and self.studio_audio is not None else "disabled")

    def toggle_recording(self):
        if self.state == "recording":
            self.stop_recording()
        elif self.state == "idle":
            if not os.getenv("GEMINI_API_KEY", "").strip():
                self.status.set(self.setup_status("Ready"))
                return
            if not self.voice or not self.voice[0].is_file():
                self.voice_editor()
                return
            try:
                self.recorder.start()
            except Exception as exc:
                self.status.set(f"Microphone error. {exc}")
                return
            self.set_state("recording", "Recording Telugu. Click Stop and send when you finish.")
            self.timer = self.root.after(60000, self.stop_recording)

    def stop_recording(self):
        self.root.after_cancel(self.timer)
        self.timer = None
        try:
            audio, rate = self.recorder.stop()
        except Exception as exc:
            self.set_state("idle", f"Microphone error. {exc}")
            return
        self.set_state("busy", "Transcribing Telugu. The first run may download the model.")
        threading.Thread(target=self.run_turn, args=(audio, rate, self.session, self.template.prompt, self.voice),
                         daemon=True).start()

    def release_models(self):
        self.recognizer.release()
        self.speaker.release()

    def model_task(self, operation):
        with self.model_lock:
            return retry_cuda_memory(operation, self.release_models)

    def run_turn(self, audio, rate, session, prompt, voice):
        stage = "Telugu transcription"
        try:
            transcript = self.model_task(lambda: self.recognizer.transcribe(audio, rate))
            if not transcript:
                self.events.put(("done", "No speech detected. Try recording again."))
                return
            self.events.put(("You", transcript))
            stage = "Gemini reply"
            reply = self.conversation.reply(session, transcript, prompt)
        except Exception as exc:
            self.report_error(stage, exc, reload_history=True)
            return
        self.events.put(("Assistant", reply))
        self.play(reply, voice)

    def play(self, reply, voice):
        try:
            self.model_task(lambda: self.speaker.speak(reply, voice))
        except Exception as exc:
            self.report_error("IndicF5 playback", exc)
        else:
            self.events.put(("done", "Ready"))

    def replay(self):
        if not self.voice or not self.voice[0].is_file():
            self.voice_editor()
            return
        self.set_state("busy", "Speaking…")
        threading.Thread(target=self.play, args=(self.last_reply, self.voice), daemon=True).start()

    def report_error(self, stage, exc, *, reload_history=False):
        message = str(exc) or type(exc).__name__
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if key:
            message = message.replace(key, "[redacted]")
        self.events.put(("reload" if reload_history else "done", f"{stage} failed. {message[:350]}"))

    def poll(self):
        while not self.events.empty():
            role, message = self.events.get_nowait()
            if role == "done":
                self.set_state("idle", message)
            elif role == "reload":
                self.show_history(status=message)
            elif role == "take":
                name, audio = message
                self.studio_audio = audio
                self.take_label.set(f"{name} · {len(audio) / TTS_RATE:.2f} s · {TTS_RATE // 1000} kHz")
                self.take_waveform.set_audio(audio, TTS_RATE)
                self.studio_status.set("Audio is ready to play or export.")
                self.set_state("idle", self.status.get())
            elif role == "studio_done":
                self.studio_status.set(message or "Playback complete.")
                self.set_state("idle", self.status.get())
            else:
                self.add_message(role, message)
                if role == "Assistant":
                    self.last_reply = message
                self.status.set("Speaking…" if role == "Assistant" else "Waiting for Gemini…")
        self.root.after(75, self.poll)

    def close(self):
        if self.reference_editor is not None:
            self.reference_editor.close()
            return
        if self.state == "busy":
            self.status.set("Wait for this turn to finish before closing.")
            return
        if self.state == "recording":
            self.root.after_cancel(self.timer)
            try:
                self.recorder.stop()
            except Exception:
                pass
        self.root.destroy()


class ReferenceVoiceEditor:
    def __init__(self, studio, *, new=False):
        self.studio = studio
        self.editing = None if new else studio.voices.active
        voice = studio.voice if self.editing else None
        self.drafts = tempfile.TemporaryDirectory(prefix="indic_reference_")
        self.timer = None
        self.meter_timer = None
        self.clip = None
        self.clip_path = None
        self.state = "idle"
        self.window, body = studio.dialog("Edit voice preset" if self.editing else "New voice preset")
        self.window.geometry("720x650")
        self.window.minsize(590, 590)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _event: self.close())
        self.path = tk.StringVar(self.window, value=str(voice[0]) if voice else "")
        self.name = tk.StringVar(self.window, value=self.editing or "")
        self.status = tk.StringVar(self.window)
        self.trim_label = tk.StringVar(self.window, value="Drag the waveform handles to select a range.")
        self.meter_label = tk.StringVar(self.window, value="Mic level")

        ttk.Label(body, text="Preset name").pack(anchor="w")
        self.name_entry = ttk.Entry(body, textvariable=self.name)
        self.name_entry.pack(fill="x", pady=(5, 10))
        ttk.Label(body, text="Reference WAV").pack(anchor="w")
        source = ttk.Frame(body)
        source.pack(fill="x", pady=(5, 8))
        self.path_entry = ttk.Entry(source, textvariable=self.path)
        self.path_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.choose_button = ttk.Button(source, text="Choose WAV…", command=self.choose)
        self.choose_button.pack(side="right")

        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(0, 12))
        self.record_button = ttk.Button(actions, command=self.record)
        self.record_button.pack(side="left", padx=(0, 8))
        self.preview_button = ttk.Button(actions, text="Play reference", command=self.preview)
        self.preview_button.pack(side="left", padx=(0, 8))
        self.asr_button = ttk.Button(actions, text="Transcribe Telugu", command=self.transcribe)
        self.asr_button.pack(side="left")

        meter_row = ttk.Frame(body)
        meter_row.pack(fill="x", pady=(0, 8))
        ttk.Label(meter_row, textvariable=self.meter_label, width=20).pack(side="left")
        self.meter = ttk.Progressbar(meter_row, maximum=100, style="Meter.Horizontal.TProgressbar")
        self.meter.pack(side="left", fill="x", expand=True)

        self.waveform = Waveform(body, on_selection=self.selection_changed)
        self.waveform.pack(fill="x")
        trim_row = ttk.Frame(body)
        trim_row.pack(fill="x", pady=(5, 12))
        ttk.Label(trim_row, textvariable=self.trim_label, style="Muted.TLabel").pack(side="left")
        self.trim_button = ttk.Button(trim_row, text="Apply trim", command=self.apply_trim)
        self.trim_button.pack(side="right")
        self.reset_button = ttk.Button(trim_row, text="Reset handles", command=self.waveform.reset)
        self.reset_button.pack(side="right", padx=(0, 8))

        ttk.Label(body, text="Exact words spoken in the reference recording").pack(anchor="w")
        self.transcript = text_box(body, height=3, undo=True)
        if voice:
            self.transcript.insert("1.0", voice[1])
        self.transcript.pack(fill="both", expand=True, pady=(5, 10))
        self.path.trace_add("write", self.source_changed)
        self.path_entry.bind("<FocusOut>", self.load_clip)
        self.path_entry.bind("<Return>", self.load_clip)

        status = ttk.Label(body, textvariable=self.status, style="Muted.TLabel", wraplength=615)
        status.pack(fill="x", pady=(0, 8))
        body.bind("<Configure>", lambda event: status.configure(wraplength=event.width - 36))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        self.save_button = ttk.Button(buttons, text="Save voice", style="Primary.TButton", command=self.save)
        self.save_button.pack(side="right")
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self.close)
        self.cancel_button.pack(side="right", padx=(0, 8))
        self.set_state("idle", "Record 4–8 seconds of clear Telugu, or choose a WAV you have permission to use.")
        if voice:
            self.load_clip()

    def set_state(self, state, message):
        self.state = state
        self.status.set(message)
        edit_state = "normal" if state == "idle" else "disabled"
        for widget in (self.name_entry, self.path_entry, self.choose_button, self.preview_button,
                       self.asr_button, self.transcript, self.save_button):
            widget.configure(state=edit_state)
        self.record_button.configure(text="Stop recording" if state == "recording" else "Record reference",
                                     state="disabled" if state == "busy" else "normal")
        self.cancel_button.configure(state="disabled" if state == "busy" else "normal")
        self.update_trim_buttons()

    def replace_transcript(self, text):
        self.transcript.delete("1.0", "end")
        self.transcript.insert("1.0", text)
        self.transcript.edit_reset()

    def source_changed(self, *_args):
        self.replace_transcript("")
        self.clip = self.clip_path = None
        self.waveform.set_audio()

    def load_clip(self, _event=None):
        if self.state != "idle" or not self.path.get().strip():
            return
        try:
            path = self.reference_path()
            if path != self.clip_path:
                sound, rate = sf.read(path, dtype="float32", always_2d=True)
                self.clip = sound, rate, sf.info(path).subtype
                self.clip_path = path
                self.waveform.set_audio(sound, rate)
        except (OSError, RuntimeError, ValueError) as exc:
            self.status.set(str(exc))

    def selection_changed(self, start, end):
        if self.clip is not None:
            self.trim_label.set(f"{start:.2f}–{end:.2f} s · Drag handles")
        else:
            self.trim_label.set("Load or record a clip to trim it.")
        self.update_trim_buttons()

    def update_trim_buttons(self):
        is_trimmed = self.waveform.start > 0 or self.waveform.end < 1
        state = "normal" if self.state == "idle" and self.clip is not None and is_trimmed else "disabled"
        self.trim_button.configure(state=state)
        self.reset_button.configure(state=state)

    def draft_audio(self, audio, rate, subtype="PCM_16"):
        wav = Path(self.drafts.name) / f"reference-{uuid4().hex[:8]}.wav"
        sf.write(wav, audio, rate, subtype=subtype)
        self.path.set(str(wav))
        self.load_clip()

    def apply_trim(self):
        sound, rate, subtype = self.clip
        start = round(self.waveform.start * len(sound))
        end = round(self.waveform.end * len(sound))
        try:
            self.draft_audio(sound[start:end], rate, subtype)
        except (OSError, RuntimeError, ValueError) as exc:
            self.status.set(f"Could not trim the clip. {exc}")
        else:
            self.status.set("Trim applied. Transcribe Telugu or enter the exact words in the trimmed clip.")

    def choose(self):
        wav = filedialog.askopenfilename(parent=self.window, filetypes=[("WAV audio", "*.wav")])
        if wav and wav != self.path.get():
            self.path.set(wav)
            self.status.set("Play the clip, then transcribe Telugu or enter the exact words.")
            self.load_clip()

    def reference_path(self):
        path = Path(self.path.get().strip()).expanduser().resolve()
        if path.suffix.lower() != ".wav" or not path.is_file():
            raise ValueError("Record or choose a WAV file first.")
        info = sf.info(path)
        if not info.format.startswith("WAV") or not info.frames:
            raise ValueError("Choose a WAV file that contains audio.")
        return path

    def record(self):
        if self.state == "recording":
            self.stop_recording()
            return
        try:
            self.studio.recorder.start()
        except Exception as exc:
            self.status.set(f"Microphone error. {exc}")
            return
        self.set_state("recording", "Recording. Speak in Telugu, then click Stop recording. Limit 15 seconds.")
        self.timer = self.window.after(15000, self.stop_recording)
        self.update_meter()

    def update_meter(self):
        recorder = self.studio.recorder
        self.meter.configure(value=min(100, recorder.peak * 100),
                             style="Clip.Horizontal.TProgressbar" if recorder.clipped else "Meter.Horizontal.TProgressbar")
        self.meter_label.set("Clipping detected" if recorder.clipped else "Mic level")
        self.meter_timer = self.window.after(50, self.update_meter)

    def stop_recording(self):
        self.window.after_cancel(self.timer)
        self.timer = None
        self.window.after_cancel(self.meter_timer)
        self.meter_timer = None
        try:
            audio, rate = self.studio.recorder.stop()
            if not audio.size:
                raise ValueError("No audio was captured. Try recording again.")
            self.set_state("idle", "Reference recorded.")
            self.draft_audio(audio, rate)
        except Exception as exc:
            self.set_state("idle", f"Could not record a reference. {exc}")
            return
        self.transcribe()

    def preview(self):
        try:
            path = self.reference_path()
        except (OSError, RuntimeError, ValueError) as exc:
            self.status.set(str(exc))
            return
        self.start_task(lambda: play_wav(path), lambda _result: "Reference played.", "Playing reference.")

    def transcribe(self):
        try:
            path = self.reference_path()
        except (OSError, RuntimeError, ValueError) as exc:
            self.status.set(str(exc))
            return

        def recognize():
            audio, rate = sf.read(path, dtype="float32", always_2d=True)
            samples = audio.mean(axis=1)
            return self.studio.model_task(lambda: self.studio.recognizer.transcribe(samples, rate))

        def show_text(text):
            if not text:
                return "No Telugu speech detected. Try recording again or enter the exact words."
            self.replace_transcript(text)
            return "Review and correct the transcript before saving."

        self.start_task(recognize, show_text, "Transcribing Telugu on this computer.")

    def start_task(self, operation, on_success, status):
        self.set_state("busy", status)
        result = queue.Queue(maxsize=1)

        def work():
            try:
                result.put((True, operation()))
            except Exception as exc:
                result.put((False, str(exc) or type(exc).__name__))

        def poll():
            try:
                succeeded, value = result.get_nowait()
            except queue.Empty:
                self.window.after(75, poll)
                return
            self.set_state("idle", "")
            self.status.set(on_success(value) if succeeded else f"Reference audio error. {value}")

        threading.Thread(target=work, daemon=True).start()
        self.window.after(75, poll)

    def save(self):
        copied = None
        try:
            reference = self.reference_path()
            words = self.transcript.get("1.0", "end-1c").strip()
            if not words:
                raise ValueError("Enter the exact words spoken in the reference recording.")
            if reference.is_relative_to(Path(self.drafts.name).resolve()):
                folder = self.studio.voice_file.parent / "reference-audio"
                folder.mkdir(parents=True, exist_ok=True)
                copied = folder / f"reference-{uuid4().hex}.wav"
                shutil.copyfile(reference, copied)
                reference = copied
            self.studio.voices.save(self.name.get(), reference, words, editing=self.editing)
        except (OSError, RuntimeError, ValueError) as exc:
            if copied is not None:
                copied.unlink(missing_ok=True)
            self.status.set(f"Could not save the voice. {exc}")
            return
        self.studio.update_voice_label()
        self.studio.status.set(self.studio.setup_status("Voice saved."))
        self.close()

    def close(self):
        if self.state == "busy":
            self.status.set("Wait for the current audio task to finish.")
            return
        if self.timer is not None:
            self.window.after_cancel(self.timer)
            self.window.after_cancel(self.meter_timer)
            try:
                self.studio.recorder.stop()
            except Exception:
                pass
        self.drafts.cleanup()
        self.studio.reference_editor = None
        self.window.destroy()
