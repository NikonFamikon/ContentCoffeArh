"""Быстрые проверки без сети: факты, шаблоны, провайдеры, текстовые утилиты.

Запуск: python -X utf8 tests/test_unit.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import content, generation, llm, templates  # noqa: E402
from app.config import config  # noqa: E402


def check_facts() -> None:
    assert len(content.FACTS) >= 30, "мало фактов"
    for fact, source in content.FACTS:
        assert source.startswith("http"), source
        assert not generation.ALCOHOL_RE.search(fact), f"алкоголь в факте: {fact}"
    assert len({fact for fact, _ in content.FACTS}) == len(content.FACTS), "дубли фактов"
    assert content.count_facts() == len(content.FACTS)


def check_fallbacks() -> None:
    assert len(content.MORNING_FALLBACKS) >= 8
    for text in content.MORNING_FALLBACKS:
        assert not generation.ALCOHOL_RE.search(text)
        assert 40 <= len(text) <= 700
    text = content.fact_fallback("Тестовый факт", "Ждём вас!")
    assert "Тестовый факт" in text and "Ждём вас!" in text


def check_templates() -> None:
    settings = {
        "brand_name": "1638",
        "brand_tone": "тепло",
        "brand_facts": "кофейня",
        "default_cta": "Ждём!",
        "hashtags": "#кофе",
        "morning_template": "Утро {brand}. {date}",
        "fact_template": "Факт: {fact}. Источник: {source}. {topic}",
    }
    assert templates.build_task("morning", settings, date_text="11.12.2026") == "Утро 1638. 11.12.2026"
    task = templates.build_task("fact", settings, fact="Ф", source="S", date_text="")
    assert task == "Факт: Ф. Источник: S."
    for key in templates.PLACEHOLDERS:
        assert key.startswith("{") and key.endswith("}")


def check_llm_helpers() -> None:
    assert llm.provider_label("deepseek") == "DeepSeek"
    assert llm.normalize_base("https://api.deepseek.com/") == "https://api.deepseek.com"
    assert llm.normalize_base("https://api.openai.com/v1/chat/completions") == "https://api.openai.com/v1"
    assert llm.mask_key("") == "не задан"
    masked = llm.mask_key("sk-1234567890abcdef")
    assert masked.startswith("sk-12") and masked.endswith("cdef") and "..." not in masked
    assert llm.PROVIDERS["deepseek"]["model"] == "deepseek-chat"
    for key, preset in llm.PROVIDERS.items():
        assert preset["label"] and preset["style"] in ("openai", "pollinations")


def check_generation_helpers() -> None:
    assert generation.clean_text("  **Привет** <b>мир</b> https://x.test  ") == "Привет <b>мир</b>"
    assert generation.clean_text('"Доброе утро"') == "Доброе утро"
    for phrase in ("бокал вина", "пивной вкус", "ликёр в латте", "коктейль"):
        assert generation.ALCOHOL_RE.search(phrase), phrase
    for phrase in ("капучино", "чай", "какао", "молоко"):
        assert not generation.ALCOHOL_RE.search(phrase), phrase
    long_text = "Слово. " * 300
    assert len(generation.clean_text(long_text)) <= generation.MAX_CHARS


def check_config() -> None:
    assert config.timezone == "Europe/Moscow"
    assert not config.validate(), config.validate()
    assert config.support_url == "https://t.me/ezzvac"


def main() -> None:
    check_facts()
    check_fallbacks()
    check_templates()
    check_llm_helpers()
    check_generation_helpers()
    check_config()
    print("ALL UNIT TESTS PASSED")


if __name__ == "__main__":
    main()
