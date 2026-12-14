import json
from pathlib import Path

from .templates import write_json


class VoicePresets:
    def __init__(self, path):
        self.path = path
        self.active = ""
        self.items = {}
        if path.is_file():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if "presets" in saved:
                self.items = saved["presets"]
                self.active = saved.get("active", "")
            elif saved.get("wav") and saved.get("transcript"):
                self.active = "Reference voice"
                self.items[self.active] = {"wav": saved["wav"], "transcript": saved["transcript"]}
            if self.active not in self.items:
                self.active = next(iter(self.items), "")

    @property
    def voice(self):
        settings = self.items.get(self.active)
        if settings:
            return Path(settings["wav"]), settings["transcript"]
        return None

    def select(self, name):
        if name not in self.items:
            raise ValueError("Choose a saved voice preset.")
        self.store(self.items, name)

    def save(self, name, path, transcript, *, editing=None):
        name = name.strip()
        if not name or len(name) > 40:
            raise ValueError("Enter a preset name with 1–40 characters.")
        existing = next((item for item in self.items if item.casefold() == name.casefold()), None)
        if existing and existing != editing:
            raise ValueError("That preset name is already in use.")
        items = self.items.copy()
        if editing:
            items.pop(editing, None)
        items[name] = {"wav": str(path), "transcript": transcript}
        self.store(items, name)

    def store(self, items, active):
        write_json(self.path, {"active": active, "presets": items, **items[active]})
        self.items, self.active = items, active
