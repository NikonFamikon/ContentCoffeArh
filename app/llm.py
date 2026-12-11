"""OpenAI-совместимые провайдеры и вызов модели с настройками из админки."""
from __future__ import annotations

import asyncio
import time

import aiohttp

from . import db
from .config import config

PROVIDERS: dict[str, dict] = {
    "deepseek": {
        "label": "DeepSeek", "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat", "needs_key": True, "style": "openai",
    },
    "openai": {
        "label": "OpenAI", "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini", "needs_key": True, "style": "openai",
    },
    "openrouter": {
        "label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini", "needs_key": True, "style": "openai",
    },
    "groq": {
        "label": "Groq", "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile", "needs_key": True, "style": "openai",
    },
    "mistral": {
        "label": "Mistral", "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-small-latest", "needs_key": True, "style": "openai",
    },
    "pollinations": {
        "label": "Pollinations (бесплатно, без ключа)", "base_url": "https://text.pollinations.ai",
        "model": "openai", "needs_key": False, "style": "pollinations",
    },
    "ollama": {
        "label": "Ollama (локально)", "base_url": "http://127.0.0.1:11434/v1",
        "model": "llama3.1", "needs_key": False, "style": "openai",
    },
    "custom": {
        "label": "Свой OpenAI-совместимый", "base_url": "",
        "model": "", "needs_key": False, "style": "openai",
    },
}


class LLMError(Exception):
    pass


def provider_label(key: str) -> str:
    return PROVIDERS.get(key, {}).get("label", key or "не выбран")


def normalize_base(url: str) -> str:
    base = (url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/openai"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
    return base


def mask_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return "не задан"
    if len(key) <= 10:
        return "•••"
    return f"{key[:5]}…{key[-4:]}"


async def get_llm() -> dict:
    settings = await db.get_settings(
        ["llm_provider", "llm_base_url", "llm_model", "llm_api_key", "llm_max_tokens"]
    )
    provider = (settings["llm_provider"] or config.llm_provider or "deepseek").strip()
    if provider not in PROVIDERS:
        provider = "custom"
    preset = PROVIDERS[provider]
    base_url = normalize_base(settings["llm_base_url"] or preset["base_url"] or config.llm_base_url)
    model = (settings["llm_model"] or preset["model"] or config.llm_model).strip()
    try:
        max_tokens = int(settings["llm_max_tokens"] or config.llm_max_tokens)
    except ValueError:
        max_tokens = 400
    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": (settings["llm_api_key"] or "").strip(),
        "max_tokens": max(50, min(max_tokens, 2000)),
        "style": preset["style"],
    }


def _endpoint(cfg: dict) -> str:
    if cfg["style"] == "pollinations":
        return f"{cfg['base_url']}/openai"
    return f"{cfg['base_url']}/chat/completions"


def _redact(text: str, cfg: dict) -> str:
    key = cfg.get("api_key") or ""
    if key and len(key) > 8:
        text = text.replace(key, mask_key(key))
    return text


async def chat(system: str, user: str, *, max_tokens: int | None = None,
               timeout: int = 90) -> str:
    cfg = await get_llm()
    if not cfg["base_url"]:
        raise LLMError("Не задан Base URL провайдера. Откройте «Нейросеть» в админке.")
    if not cfg["model"]:
        raise LLMError("Не задана модель. Откройте «Нейросеть» в админке.")
    if PROVIDERS[cfg["provider"]]["needs_key"] and not cfg["api_key"]:
        raise LLMError("Не задан API-ключ. Откройте «Нейросеть» в админке.")

    body = {
        "model": cfg["model"],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_tokens": max_tokens or cfg["max_tokens"],
        "stream": False,
    }
    if cfg["style"] == "pollinations":
        body["referrer"] = "coffee1638"
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    url = _endpoint(cfg)
    attempts = 2 if cfg["style"] == "pollinations" else 1
    last_error = ""
    for attempt in range(attempts):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
                async with session.post(url, json=body, headers=headers) as response:
                    raw = await response.text()
                    if response.status != 200:
                        last_error = f"HTTP {response.status}: {raw[:300]}"
                        if response.status == 429 and attempt + 1 < attempts:
                            await asyncio.sleep(15)
                            continue
                        raise LLMError(_redact(last_error, cfg))
                    data = await response.json(content_type=None)
        except LLMError:
            raise
        except asyncio.TimeoutError as exc:
            raise LLMError("Модель не ответила за 90 секунд.") from exc
        except aiohttp.ClientError as exc:
            raise LLMError(f"Сеть недоступна: {exc}") from exc
        except ValueError as exc:
            raise LLMError("Провайдер вернул не JSON.") from exc
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Неожиданный ответ провайдера: {str(data)[:200]}") from exc
        if isinstance(content, list):
            content = " ".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not content or not str(content).strip():
            raise LLMError("Модель вернула пустой ответ.")
        return str(content).strip()
    raise LLMError(_redact(last_error or "Не удалось получить ответ.", cfg))


async def test_connection() -> tuple[bool, str]:
    started = time.monotonic()
    try:
        cfg = await get_llm()
        answer = await chat("Ты тестовый ассистент.", "Ответь одним словом: работает", max_tokens=16)
        elapsed = round(time.monotonic() - started, 1)
        return True, f"✅ {provider_label(cfg['provider'])} · {cfg['model']}\nОтвет: {answer[:80]} · {elapsed} с"
    except Exception as exc:
        return False, f"❌ {exc}"
