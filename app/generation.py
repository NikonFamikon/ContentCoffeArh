"""Генерация текста поста с проверками и резервными текстами."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from . import content, db, knowledge, llm, templates
from .config import config

log = logging.getLogger(__name__)
TZ = ZoneInfo(config.timezone)
MAX_CHARS = 700

SYSTEM_TEMPLATE = (
    "Ты редактор Telegram-канала кофейни «{brand}». Пиши по-русски живо и тепло, "
    "без канцелярита, кликбейта и пафоса.\n"
    "Тон: {tone}.\n"
    "2–4 коротких предложения, до 600 символов, без markdown и без кавычек вокруг текста.\n"
    "Не выдумывай цены, акции, адреса, меню, даты, график и наличие. Не обещай пользу для здоровья.\n"
    "Если в задании есть «Материалы базы знаний», бери сведения только из них "
    "и не добавляй факты, которых там нет.\n"
    "Только безалкогольные напитки: кофе, чай, какао, молоко. Алкоголь запрещён.\n"
    "Верни только готовый текст поста, без пояснений."
)

KNOWLEDGE_SYSTEM_TEMPLATE = (
    "Ты ассистент кофейни «{brand}». Отвечай по-русски кратко и по делу, "
    "опираясь только на материалы, которые приложены к вопросу.\n"
    "Не используй свои знания и не придумывай факты, цены, адреса и даты.\n"
    "Если в материалах нет ответа, честно скажи: «В загруженных материалах нет ответа на этот вопрос».\n"
    "Верни только ответ, без пояснений и без markdown."
)

ALCOHOL_RE = re.compile(
    r"\b(алкогол\w*|вино|вина|винн\w*|пиво|пивн\w*|ликёр\w*|ликер\w*|коктейл\w*|виски|"
    r"ром|джин|водк\w*|шампан\w*|сидр\w*|бренди|коньяк\w*|текил\w*|абсент\w*|"
    r"апероль|мохито|глинтвейн\w*|просекко)",
    re.IGNORECASE,
)


def clean_text(raw: str) -> str:
    text = (raw or "").strip()
    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    text = text.strip().strip('"«»“”')
    text = text.replace("**", "").replace("__", "")
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    if len(text) > MAX_CHARS:
        cut = text[: MAX_CHARS - 1]
        if " " in cut[cut.rfind(".") + 1:]:
            cut = cut[: cut.rfind(".") + 1] or cut
        text = cut.rstrip(" ,;:—-") + "…"
    return text


def _system_prompt(settings: dict[str, str]) -> str:
    return SYSTEM_TEMPLATE.format(
        brand=settings.get("brand_name") or "1638",
        tone=settings.get("brand_tone") or "тёплый и дружелюбный",
    )


def _custom_fallback(topic: str) -> str:
    topic = topic.strip().rstrip(".!?") or "кофе"
    return (
        f"{topic[:1].upper()}{topic[1:]}\n\n"
        "Заглядывайте в 1638 за любимым напитком — бариста уже за стойкой. "
        "Расскажите, что вам приготовить сегодня?"
    )


def _knowledge_query(kind: str, topic: str, fact: str, brand: str) -> str:
    if kind == "fact":
        return fact
    if kind == "morning":
        return f"утренний пост капучино кофейня {brand}"
    return topic.strip() or f"кофе кофейня {brand}"

async def _knowledge_block(query: str) -> tuple[str, list[dict[str, str]]]:
    """Возвращает фрагменты загруженных материалов для опоры ответа."""
    if not query.strip():
        return "", []
    try:
        return await knowledge.context_for(query)
    except Exception:  # noqa: BLE001 — база знаний не должна ломать генерацию
        log.exception("Не удалось прочитать базу знаний")
        return "", []


async def generate_post(kind: str, *, topic: str = "", instruction: str = "") -> dict:
    """Генерирует пост. При недоступности ИИ возвращает резервный текст."""
    settings = await db.get_settings()
    brand = settings.get("brand_name") or "1638"
    date_text = datetime.now(TZ).strftime("%d.%m.%Y")
    fact = source = fact_hash = ""
    if kind == "fact":
        fact, source, fact_hash = await content.pick_fact()
        task = templates.build_task("fact", settings, fact=fact, source=source, date_text=date_text)
    elif kind == "morning":
        task = templates.build_task("morning", settings, date_text=date_text)
    else:
        task = f"Напиши пост для Telegram-канала кофейни «{brand}» на тему: {topic.strip() or 'кофе'}."

    knowledge_sources: list[dict[str, str]] = []
    # Утренний пост идёт по жёсткому шаблону — материалы в него не подмешиваем.
    if settings.get("kb_enabled") == "1" and kind != "morning":
        block, knowledge_sources = await _knowledge_block(
            _knowledge_query(kind, topic, fact, brand)
        )
        if block:
            task += (
                "\n\nМатериалы базы знаний (используй только эти сведения; "
                "если чего-то нет в материалах — не добавляй):\n"
                f"{block}\n\n"
                "Напиши пост, опираясь на материалы. Не пересказывай их дословно "
                "и не вставляй служебные заголовки."
            )
    if instruction.strip():
        task += "\nДополнительно: " + instruction.strip()

    ai_ok = True
    error = ""
    text = ""
    try:
        raw = await llm.chat(_system_prompt(settings), task)
        text = clean_text(raw)
        if not text:
            raise llm.LLMError("Модель вернула пустой текст.")
        if ALCOHOL_RE.search(text):
            raise llm.LLMError("В тексте упомянут алкоголь.")
    except Exception as exc:
        ai_ok = False
        error = str(exc)[:300]
        log.warning("ИИ недоступен (%s), использую резервный текст", error)
        if kind == "morning":
            text = content.morning_fallback()
        elif kind == "fact":
            text = content.fact_fallback(fact, settings.get("default_cta") or "Ждём вас в 1638!")
        else:
            text = _custom_fallback(topic)

    if fact_hash:
        await db.mark_fact_used(fact_hash)
    return {"text": text, "ai_ok": ai_ok, "error": error, "fact": fact,
            "source": source, "materials": knowledge_sources}


async def answer_from_knowledge(question: str, *, limit: int = 4) -> dict:
    """Отвечает на вопрос строго по загруженным материалам."""
    question = (question or "").strip()
    if len(question) < 3:
        raise ValueError("Вопрос слишком короткий.")
    settings = await db.get_settings()
    brand = settings.get("brand_name") or "1638"
    results = await knowledge.search(question, limit=limit)
    if not results:
        return {
            "answer": "В загруженных материалах нет ответа на этот вопрос.",
            "found": False, "sources": [], "ai_ok": True,
        }
    context = knowledge.build_context(results)
    system = KNOWLEDGE_SYSTEM_TEMPLATE.format(brand=brand)
    task = (
        f"Вопрос: {question}\n\n"
        f"Материалы базы знаний:\n{context}\n\n"
        "Ответь на вопрос только по этим материалам. Если ответа в них нет — "
        "скажи, что в загруженных материалах нет ответа."
    )
    raw = await llm.chat(system, task)
    answer = clean_text(raw)
    if not answer:
        raise llm.LLMError("Модель вернула пустой ответ.")
    return {
        "answer": answer,
        "found": True,
        "sources": knowledge.sources(results),
        "ai_ok": True,
    }


async def rewrite_text(text: str, instruction: str) -> str:
    settings = await db.get_settings()
    task = (
        f"Текущий текст поста:\n{text.strip()[:1500]}\n\n"
        f"Правки редактора: {instruction.strip()}\n\n"
        "Верни только новый текст поста."
    )
    raw = await llm.chat(_system_prompt(settings), task)
    result = clean_text(raw)
    if not result:
        raise llm.LLMError("Модель вернула пустой текст.")
    if ALCOHOL_RE.search(result):
        raise llm.LLMError("В тексте упомянут алкоголь — правка отклонена.")
    return result
