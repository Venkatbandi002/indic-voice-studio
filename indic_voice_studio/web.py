import json
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import soundfile as sf

from .conversation import Conversation, History
from .indic_asr import TeluguConformer
from .providers import PROVIDERS, ChatProvider, default_model, provider_options
from .speech import TTS_REVISION, Speaker, export_wav, retry_cuda_memory
from .templates import Templates, write_json
from .voices import VoicePresets

STATIC = Path(__file__).with_name("web_ui")
MAX_BODY = 24 * 1024 * 1024


class Studio:
    def __init__(self, data):
        self.data = data
        self.history = History(data / "conversations.sqlite3")
        self.templates = Templates(data / "templates")
        self.voices = VoicePresets(data / "voice.json")
        self.settings = data / "web-settings.json"
        self.provider = "gemini"
        self.models = {}
        if self.settings.is_file():
            saved = json.loads(self.settings.read_text(encoding="utf-8"))
            self.provider = saved["provider"] if saved.get("provider") in PROVIDERS else "gemini"
            self.models = saved.get("models", {})
        self.speaker = Speaker()
        self.recognizer = TeluguConformer()
        self.request_lock = threading.Lock()
        self.model_lock = threading.Lock()
        self.clips = {}
        self.reply_key = None
        self.status = ""

    def state(self):
        return {
            "providers": provider_options(), "provider": self.provider, "models": self.models,
            "templates": [vars(template) for template in self.templates.list()],
            "voices": [{"name": name, "transcript": item["transcript"]} for name, item in self.voices.items.items()],
            "voice": self.voices.active, "status": self.status,
        }

    def model_task(self, operation):
        with self.model_lock:
            return retry_cuda_memory(operation, self.release_models)

    def release_models(self):
        self.speaker.release()
        self.recognizer.release()

    def warm(self):
        cache = Path(os.getenv("HF_HUB_CACHE") or Path(os.getenv("HF_HOME", "")) / "hub")
        if not (cache / "models--ai4bharat--IndicF5" / "snapshots" / TTS_REVISION).is_dir():
            return
        try:
            with self.model_lock:
                self.speaker.load()
        except Exception:
            # The next generation will retry and report an actionable error.
            pass

    def template(self, key):
        item = next((template for template in self.templates.list() if template.key == key), None)
        if not item:
            raise ValueError("Choose a prompt template.")
        return item

    def session(self, key, session):
        session = int(session)
        if (session,) not in self.history.sessions(key):
            raise ValueError("Choose a conversation for this template.")
        return session

    def audio_text(self, wav):
        if sf.info(BytesIO(wav)).format not in {"WAV", "WAVEX"}:
            raise ValueError("Choose a WAV recording.")
        samples, rate = sf.read(BytesIO(wav), dtype="float32", always_2d=True)
        self.status = "Transcribing Telugu"
        words = self.model_task(lambda: self.recognizer.transcribe(samples.mean(axis=1), rate))
        if not words:
            raise ValueError("No Telugu speech detected. Try a clearer recording or enter the text.")
        return words

    def synthesize(self, text, clip):
        voice = self.voices.voice
        if not voice or not voice[0].is_file():
            raise ValueError("Choose a voice preset with a working reference WAV.")
        info = voice[0].stat()
        key = (text, voice, info.st_size, info.st_mtime_ns)
        if clip == "reply" and self.reply_key == key and "reply" in self.clips:
            return
        self.status = "Generating speech on CUDA"
        audio = self.model_task(lambda: self.speaker.generate(text, voice))
        wav = BytesIO()
        export_wav(wav, audio)
        self.clips[clip] = wav.getvalue()
        if clip == "reply":
            self.reply_key = key

    def save_voice(self, params, wav):
        name = params["name"]
        editing = params.get("editing") or None
        transcript = params["transcript"].strip()
        if not transcript:
            raise ValueError("Enter the exact words spoken in the reference clip.")
        new_path = None
        if wav:
            info = sf.info(BytesIO(wav))
            if info.format not in {"WAV", "WAVEX"} or not info.frames:
                raise ValueError("Choose or record a valid WAV clip.")
            folder = self.data / "reference-audio"
            folder.mkdir(parents=True, exist_ok=True)
            new_path = folder / f"reference-{uuid4().hex}.wav"
            path = new_path
        elif editing in self.voices.items:
            path = Path(self.voices.items[editing]["wav"])
        else:
            raise ValueError("Record or import a WAV before saving the preset.")
        try:
            if new_path:
                new_path.write_bytes(wav)
            self.voices.save(name, path, transcript, editing=editing)
        except Exception:
            if new_path:
                new_path.unlink(missing_ok=True)
            raise

    def mutate(self, route, params, payload):
        if route == "provider":
            name = params["provider"]
            model = params["model"].strip()
            if name not in PROVIDERS or not model or len(model) > 200:
                raise ValueError("Choose a provider and enter a valid model ID.")
            models = {**self.models, name: model}
            write_json(self.settings, {"provider": name, "models": models})
            self.provider, self.models = name, models
        elif route == "sessions":
            key = self.template(params["template"]).key
            sessions = self.history.sessions(key)
            selected = self.history.new(key) if params.get("new") or not sessions else sessions[0][0]
            return {"id": selected, "sessions": [row[0] for row in self.history.sessions(key)]}
        elif route == "delete":
            self.history.clear(self.session(params["template"], params["session"]))
        elif route == "template":
            editing = self.template(params["editing"]) if params.get("editing") else None
            item = self.templates.save(params["title"], params["prompt"], editing)
            return {"id": item.key}
        elif route == "voice-select":
            self.voices.select(params["name"])
        elif route == "voice-save":
            self.save_voice(params, payload)
        elif route == "transcribe":
            return {"text": self.audio_text(payload)}
        elif route == "script":
            text = params["text"].strip()
            if not text:
                raise ValueError("Enter the text you want to generate.")
            self.synthesize(text, "script")
        elif route in {"turn", "replay"}:
            template = self.template(params["template"])
            session = self.session(template.key, params["session"])
            if route == "replay":
                turns = self.history.display(session)
                if not turns:
                    raise ValueError("This conversation has no reply to play.")
                self.synthesize(turns[-1][1], "reply")
                return {}
            model = self.models.get(self.provider) or default_model(self.provider)
            key = PROVIDERS[self.provider].key
            if not os.getenv(key, "").strip():
                raise ValueError(f"Set {key} in .env and restart the app.")
            text = self.audio_text(payload) if payload else params["text"].strip()
            if not text:
                raise ValueError("Record a message or enter text.")
            self.status = f"Waiting for {PROVIDERS[self.provider].label}"
            reply = Conversation(self.history, ChatProvider(self.provider, model)).reply(session, text, template.prompt)
            voiced = self.voices.voice is not None
            if voiced:
                self.synthesize(reply, "reply")
            return {"voiced": voiced}
        else:
            raise ValueError("Unknown studio action.")
        return {}


def make_server(data, port=0):
    studio = Studio(data)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        @property
        def expected_host(self):
            return f"127.0.0.1:{self.server.server_port}"

        def send_data(self, status, body, kind="application/json; charset=utf-8", *, download=False):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="speech.wav"')
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; media-src 'self' blob:; object-src 'none'; "
                             "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def json(self, data, status=200):
            self.send_data(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

        def do_GET(self):
            if self.headers.get("Host") != self.expected_host:
                self.json({"error": "Open the studio at its local address."}, 403)
                return
            url = urlsplit(self.path)
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            files = {"/": ("index.html", "text/html"), "/studio.css": ("studio.css", "text/css"),
                     "/studio.js": ("studio.js", "text/javascript"), "/capture.js": ("capture.js", "text/javascript")}
            try:
                if url.path in files:
                    file, kind = files[url.path]
                    self.send_data(200, (STATIC / file).read_bytes(), kind + "; charset=utf-8")
                elif url.path == "/api/state":
                    self.json(studio.state())
                elif url.path == "/api/status":
                    self.json({"status": studio.status})
                elif url.path == "/api/history":
                    session = studio.session(query["template"], query["session"])
                    self.json({"turns": studio.history.display(session)})
                elif url.path == "/api/reference":
                    path = Path(studio.voices.items[query["name"]]["wav"])
                    self.send_data(200, path.read_bytes(), "audio/wav")
                elif url.path.startswith("/api/clip/"):
                    self.send_data(200, studio.clips[url.path.rsplit("/", 1)[1]], "audio/wav",
                                   download=query.get("download") == "1")
                else:
                    self.json({"error": "Not found."}, 404)
            except (KeyError, OSError, ValueError):
                self.json({"error": "The requested recording or conversation is unavailable."}, 404)

        def do_POST(self):
            origin = f"http://{self.expected_host}"
            if self.headers.get("Host") != self.expected_host or self.headers.get("Origin") != origin:
                self.json({"error": "This request must come from the local studio."}, 403)
                return
            if not studio.request_lock.acquire(blocking=False):
                self.json({"error": "Wait for the current studio task to finish."}, 409)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= MAX_BODY:
                    raise ValueError("Choose a smaller WAV or a shorter script (24 MiB maximum).")
                url = urlsplit(self.path)
                if not url.path.startswith("/api/"):
                    raise ValueError("Unknown studio action.")
                payload = self.rfile.read(size)
                kind = self.headers.get_content_type()
                if kind == "application/json":
                    params, payload = json.loads(payload), b""
                    if not isinstance(params, dict):
                        raise ValueError("Send a studio settings object.")
                elif kind == "audio/wav":
                    params = {key: values[0] for key, values in parse_qs(url.query).items()}
                else:
                    raise ValueError("Send studio settings or a WAV file.")
                result = studio.mutate(url.path.removeprefix("/api/"), params, payload)
                self.json(result)
            except (ValueError, RuntimeError, OSError, KeyError, TypeError, AttributeError) as exc:
                self.json({"error": str(exc) or type(exc).__name__}, 400)
            except Exception:
                self.json({"error": "The studio could not finish this request."}, 500)
            finally:
                studio.status = ""
                studio.request_lock.release()

    return ThreadingHTTPServer(("127.0.0.1", port), Handler), studio


def run(data, open_browser=True, *, desktop=False):
    server, studio = make_server(data)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Indic Voice Studio: {url}", flush=True)
    threading.Thread(target=studio.warm, daemon=True).start()
    with server:
        try:
            if desktop:
                from .desktop import DesktopUnavailable, open_window

                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    open_window(url, data)
                except DesktopUnavailable as exc:
                    print(f"{exc} Opening browser mode.", flush=True)
                else:
                    return
                finally:
                    server.shutdown()
                    worker.join()
            if open_browser:
                threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
            server.serve_forever()
        except KeyboardInterrupt:
            pass
