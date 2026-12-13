import json
import os
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


@dataclass(frozen=True)
class Template:
    key: str
    title: str
    prompt: str


def write_json(target, value):
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(f".{uuid4().hex}.tmp")
    try:
        staging.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


class Templates:
    def __init__(self, folder):
        self.folder = folder
        prompt = Path(__file__).with_name("default_prompt.txt").read_text(encoding="utf-8").strip()
        self.default = Template("assistant", "Assistant", prompt)

    def list(self):
        items = []
        for file in self.folder.glob("*.json"):
            values = json.loads(file.read_text(encoding="utf-8"))
            items.append(Template(file.stem, values["title"], values["prompt"]))
        return [self.default, *sorted(items, key=lambda item: item.title.casefold())]

    def save(self, title, prompt, template=None):
        title, prompt = title.strip(), prompt.strip()
        if not title or len(title) > 40 or not prompt:
            raise ValueError("Enter a title of up to 40 characters and a prompt.")
        if template and template.key == self.default.key:
            raise ValueError("Save a copy to customize Assistant.")
        key = template.key if template else uuid4().hex
        if any(item.key != key and item.title.casefold() == title.casefold() for item in self.list()):
            raise ValueError("Choose a title that differs from your other templates.")
        write_json(self.folder / f"{key}.json", {"title": title, "prompt": prompt})
        return Template(key, title, prompt)
