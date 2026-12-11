"""Настройки окружения. Секреты хранятся только в .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _admins(raw: str) -> tuple[int, ...]:
    result = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            result.append(int(part))
    return tuple(dict.fromkeys(result))


@dataclass
class Config:
    bot_token: str = _env("TG_BOT_TOKEN")
    admin_ids: tuple[int, ...] = _admins(_env("TG_ADMIN_ID"))
    channel_id: str = _env("TG_CHANNEL_ID")
    timezone: str = _env("TIMEZONE", "Europe/Moscow")
    support_url: str = _env("SUPPORT_URL", "https://t.me/ezzvac")
    morning_time: str = _env("MORNING_TIME", "09:00")
    fact_time: str = _env("FACT_TIME", "14:00")
    llm_provider: str = _env("LLM_PROVIDER", "deepseek")
    llm_base_url: str = _env("LLM_BASE_URL", "https://api.deepseek.com")
    llm_api_key: str = _env("LLM_API_KEY")
    llm_model: str = _env("LLM_MODEL", "deepseek-chat")
    llm_max_tokens: int = _env_int("LLM_MAX_TOKENS", 400)
    vk_token: str = _env("VK_TOKEN")
    vk_group_id: str = _env("VK_GROUP_ID")
    vk_api_version: str = _env("VK_API_VERSION", "5.199")
    db_path: Path = BASE_DIR / _env("DB_PATH", "data/bot.sqlite3")
    media_dir: Path = BASE_DIR / _env("MEDIA_DIR", "data/media")

    def validate(self) -> list[str]:
        problems = []
        if not self.bot_token:
            problems.append("TG_BOT_TOKEN не задан")
        if not self.admin_ids:
            problems.append("TG_ADMIN_ID не задан")
        try:
            ZoneInfo(self.timezone)
        except Exception:
            problems.append(f"Неизвестный часовой пояс: {self.timezone}")
        return problems


config = Config()
