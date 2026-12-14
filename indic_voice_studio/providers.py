import os
from dataclasses import dataclass

import httpx

from .conversation import Gemini


@dataclass(frozen=True)
class Provider:
    label: str
    key: str
    model: str
    endpoint: str = ""


PROVIDERS = {
    "gemini": Provider("Google Gemini", "GEMINI_API_KEY", "gemini-3.5-flash-lite"),
    "openai": Provider("OpenAI", "OPENAI_API_KEY", "gpt-4.1-mini",
                       "https://api.openai.com/v1/chat/completions"),
    "openrouter": Provider("OpenRouter", "OPENROUTER_API_KEY", "openai/gpt-4.1-mini",
                           "https://openrouter.ai/api/v1/chat/completions"),
    "anthropic": Provider("Anthropic Claude", "ANTHROPIC_API_KEY", "claude-haiku-5-5",
                          "https://api.anthropic.com/v1/messages"),
    "groq": Provider("Groq", "GROQ_API_KEY", "llama-3.3-70b-versatile",
                     "https://api.groq.com/openai/v1/chat/completions"),
}


def default_model(name):
    return os.getenv(f"{name.upper()}_MODEL", "").strip() or PROVIDERS[name].model


def provider_options():
    return [
        {"id": name, "label": provider.label, "model": default_model(name),
         "keyName": provider.key, "configured": bool(os.getenv(provider.key, "").strip())}
        for name, provider in PROVIDERS.items()
    ]


class ChatProvider:
    def __init__(self, name, model):
        self.name = name
        self.provider = PROVIDERS[name]
        self.model = model
        self.gemini = Gemini(model) if name == "gemini" else None

    def generate(self, instruction, contents):
        service = self.provider
        key = os.getenv(service.key, "").strip()
        if not key:
            raise RuntimeError(f"Set {service.key} in .env and restart the app.")
        if self.gemini:
            try:
                return self.gemini.generate(instruction, contents)
            except Exception:
                raise RuntimeError("Gemini could not complete the request. Check the API key, model and connection.") from None

        if isinstance(contents, str):
            messages = [{"role": "user", "content": contents}]
        else:
            messages = [{"role": "assistant" if item["role"] == "model" else "user",
                         "content": "\n".join(part["text"] for part in item["parts"])}
                        for item in contents]
        if self.name == "anthropic":
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
            body = {"model": self.model, "system": instruction, "messages": messages, "max_tokens": 1024}
        else:
            headers = {"Authorization": f"Bearer {key}"}
            body = {"model": self.model, "messages": [{"role": "system", "content": instruction}, *messages]}
        try:
            response = httpx.post(service.endpoint, headers=headers, json=body, timeout=45)
        except httpx.RequestError:
            raise RuntimeError(f"Could not reach {service.label}. Check your connection.") from None
        if response.status_code >= 400:
            raise RuntimeError(f"{service.label} returned HTTP {response.status_code}. Check the API key, model and quota.")
        try:
            result = response.json()
            if self.name == "anthropic":
                answer = "\n".join(item["text"] for item in result["content"] if item["type"] == "text")
            else:
                answer = result["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError, ValueError):
            raise RuntimeError(f"{service.label} sent an unexpected response.") from None
        if not isinstance(answer, str) or not answer.strip():
            raise RuntimeError(f"{service.label} returned an empty reply.")
        return answer.strip()
