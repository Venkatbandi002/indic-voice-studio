import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import soundfile as sf

from .conversation import Conversation, Gemini, History
from .indic_asr import TeluguConformer
from .speech import Recorder, Speaker, retry_cuda_memory
from .templates import Templates, write_json


BACKGROUND = "#101418"
PANEL = "#191f25"
INSET = "#12171c"
TEXT = "#edf4f0"
MUTED = "#a7b6b6"
GREEN = "#bbefb5"
BORDER = "#303c42"


def style_ui(root):
    root.configure(bg=BACKGROUND)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10), background=BACKGROUND, foreground=TEXT)
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("Panel.TLabel", background=PANEL)
    style.configure("Caption.TLabel", background=PANEL, foreground=MUTED)
    style.configure("Section.TLabel", background=PANEL, font=("Segoe UI Semibold", 12))
    style.configure("Title.TLabel", font=("Segoe UI Semibold", 24))
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Status.TLabel", foreground=GREEN)
    style.configure("TButton", background=BORDER, foreground=TEXT, borderwidth=0, padding=(11, 8))
    style.map("TButton", background=[("disabled", PANEL), ("active", "#42535a")],
              foreground=[("disabled", "#798787")])
    style.configure("Primary.TButton", background=GREEN, foreground=BACKGROUND,
                    padding=(17, 10), font=("Segoe UI Semibold", 11))
    style.map("Primary.TButton", background=[("disabled", PANEL), ("active", "#d3f6cd")])
    style.configure("TCombobox", fieldbackground=INSET, bordercolor=BORDER, padding=6, arrowsize=15)
    style.map("TCombobox", fieldbackground=[("readonly", INSET)], foreground=[("readonly", TEXT)])
    style.configure("TEntry", fieldbackground=INSET, bordercolor=BORDER, padding=6, insertcolor=TEXT)
    style.configure("Vertical.TScrollbar", background=BORDER, troughcolor=PANEL, borderwidth=0, arrowsize=10)
    root.option_add("*TCombobox*Listbox.background", INSET)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", BORDER)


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
        self.voice = self.load_voice()
        self.conversation = Conversation(self.history, Gemini(gemini_model))
        self.recognizer = TeluguConformer()
        self.recorder = Recorder()
        self.speaker = Speaker()
        self.events = queue.Queue()
        self.timer = None
        self.state = "idle"
        self.last_reply = ""
        self.prompt_name = tk.StringVar()
        self.session_name = tk.StringVar()
        self.status = tk.StringVar()
        self.voice_name = tk.StringVar()

        root.title("Indic Voice Studio")
        root.geometry("1080x700")
        root.minsize(810, 560)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style_ui(root)
        self.build_layout()
        self.refresh_templates()
        self.update_voice_label()
        root.after(75, self.poll)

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
        ttk.Label(sidebar, text="Prompt template", style="Section.TLabel").grid(row=0, sticky="w")
        self.prompt_picker = ttk.Combobox(sidebar, textvariable=self.prompt_name, state="readonly", width=20)
        self.prompt_picker.grid(row=1, sticky="ew", pady=(7, 7))
        self.prompt_picker.bind("<<ComboboxSelected>>", self.refresh_sessions)
        prompt_actions = ttk.Frame(sidebar, style="Panel.TFrame")
        prompt_actions.grid(row=2, sticky="ew")
        self.new_prompt = ttk.Button(prompt_actions, text="New prompt", command=self.prompt_editor)
        self.new_prompt.pack(side="left", padx=(0, 6))
        self.edit_prompt = ttk.Button(prompt_actions, command=lambda: self.prompt_editor(self.template))
        self.edit_prompt.pack(side="left")

        ttk.Separator(sidebar).grid(row=3, sticky="ew", pady=17)
        ttk.Label(sidebar, text="Conversations", style="Section.TLabel").grid(row=4, sticky="w")
        self.session_picker = ttk.Combobox(sidebar, textvariable=self.session_name, state="readonly", width=20)
        self.session_picker.grid(row=5, sticky="ew", pady=(7, 7))
        self.session_picker.bind("<<ComboboxSelected>>", self.show_history)
        session_actions = ttk.Frame(sidebar, style="Panel.TFrame")
        session_actions.grid(row=6, sticky="ew")
        self.new_session_button = ttk.Button(session_actions, text="New chat", command=self.new_session)
        self.new_session_button.pack(side="left", padx=(0, 6))
        self.clear_button = ttk.Button(session_actions, text="Delete chat", command=self.clear_session)
        self.clear_button.pack(side="left")

        ttk.Separator(sidebar).grid(row=7, sticky="ew", pady=17)
        ttk.Label(sidebar, text="Speaking voice", style="Section.TLabel").grid(row=8, sticky="w")
        ttk.Label(sidebar, textvariable=self.voice_name, style="Caption.TLabel", wraplength=226).grid(row=9, sticky="w", pady=(4, 8))
        self.voice_button = ttk.Button(sidebar, text="Voice settings", command=self.voice_editor)
        self.voice_button.grid(row=10, sticky="w")

        main = ttk.Frame(shell, style="Panel.TFrame", padding=16)
        main.grid(row=1, column=1, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)
        ttk.Label(main, text="Conversation", style="Section.TLabel").grid(row=0, sticky="w", pady=(0, 10))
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

    def load_voice(self):
        if self.voice_file.exists():
            data = json.loads(self.voice_file.read_text(encoding="utf-8"))
            return Path(data["wav"]), data["transcript"]
        return None

    def update_voice_label(self):
        self.voice_name.set(self.voice[0].name if self.voice else "Choose a reference WAV to enable speech.")

    def voice_editor(self):
        window, body = self.dialog("Speaking voice")
        path = tk.StringVar(value=str(self.voice[0]) if self.voice else "")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(0, 12))
        ttk.Entry(row, textvariable=path).pack(side="left", fill="x", expand=True, padx=(0, 8))

        def choose():
            wav = filedialog.askopenfilename(parent=window, filetypes=[("WAV audio", "*.wav")])
            if wav and wav != path.get():
                path.set(wav)
                transcript.delete("1.0", "end")

        ttk.Button(row, text="Choose WAV…", command=choose).pack(side="right")
        ttk.Label(body, text="Exact words spoken in the reference recording").pack(anchor="w")
        transcript = text_box(body, height=5, undo=True)
        if self.voice:
            transcript.insert("1.0", self.voice[1])
        transcript.pack(fill="both", expand=True, pady=(5, 12))

        def save():
            words = transcript.get("1.0", "end-1c").strip()
            try:
                reference = Path(path.get().strip()).expanduser().resolve()
                if reference.suffix.lower() != ".wav" or not reference.is_file() or not words:
                    raise ValueError("Choose a WAV file and enter the exact words spoken in it.")
                info = sf.info(reference)
                if not info.format.startswith("WAV") or not info.frames:
                    raise ValueError("Choose a WAV file that contains audio.")
                write_json(self.voice_file, {"wav": str(reference), "transcript": words})
            except (OSError, ValueError, RuntimeError, sf.LibsndfileError) as exc:
                messagebox.showerror("Speaking voice", str(exc), parent=window)
                return
            self.voice = reference, words
            self.update_voice_label()
            self.set_state("idle", self.setup_status("Voice saved."))
            window.destroy()

        ttk.Button(body, text="Save voice", style="Primary.TButton", command=save).pack(anchor="e")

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
        for picker in (self.prompt_picker, self.session_picker):
            picker.configure(state="readonly" if state == "idle" else "disabled")
        for button in (self.new_prompt, self.edit_prompt, self.new_session_button, self.clear_button, self.voice_button):
            button.configure(state="normal" if state == "idle" else "disabled")
        self.replay_button.configure(state="normal" if state == "idle" and self.last_reply else "disabled")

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

    def run_turn(self, audio, rate, session, prompt, voice):
        stage = "Telugu transcription"
        try:
            transcript = retry_cuda_memory(lambda: self.recognizer.transcribe(audio, rate), self.release_models)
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
            retry_cuda_memory(lambda: self.speaker.speak(reply, voice), self.release_models)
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
            else:
                self.add_message(role, message)
                if role == "Assistant":
                    self.last_reply = message
                self.status.set("Speaking…" if role == "Assistant" else "Waiting for Gemini…")
        self.root.after(75, self.poll)

    def close(self):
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
