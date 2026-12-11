"""Редактируемые шаблоны заданий для нейросети."""
from __future__ import annotations

DEFAULT_MORNING_TEMPLATE = (
    "Напиши утренний пост для Telegram-канала кофейни «{brand}».\n"
    "Пожелай доброго утра тепло и по-дружески, от лица кофейни.\n"
    "Обязательно упомяни стаканчик согревающего ароматного капучино от бариста кофейни 1638.\n"
    "Пригласи заглянуть этим утром. Без цен, адресов и выдуманных фактов."
)

DEFAULT_FACT_TEMPLATE = (
    "Напиши дневной познавательный пост для Telegram-канала кофейни «{brand}».\n"
    "Построй пост на этом факте: {fact}\n"
    "Источник (не вставляй ссылку в текст): {source}\n"
    "Объясни факт простыми словами за 2–4 предложения, без новых цифр и дат.\n"
    "В конце легко пригласи на напиток."
)

PLACEHOLDERS = {
    "{brand}": "название кофейни",
    "{tone}": "тон текста",
    "{brand_facts}": "проверенные факты о кофейне",
    "{cta}": "приглашение в конце",
    "{hashtags}": "хэштеги",
    "{fact}": "факт дня (для дневного поста)",
    "{source}": "источник факта (в текст не вставлять)",
    "{date}": "сегодняшняя дата",
    "{topic}": "тема ручного поста",
}


def render(template: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        template = template.replace("{" + key + "}", value or "")
    return template


def build_task(
    kind: str,
    settings: dict[str, str],
    *,
    fact: str = "",
    source: str = "",
    date_text: str = "",
    topic: str = "",
) -> str:
    template = (settings.get(f"{kind}_template") or "").strip()
    if not template:
        template = DEFAULT_MORNING_TEMPLATE if kind == "morning" else DEFAULT_FACT_TEMPLATE
    return render(template, {
        "brand": settings.get("brand_name", "1638"),
        "tone": settings.get("brand_tone", ""),
        "brand_facts": settings.get("brand_facts", ""),
        "cta": settings.get("default_cta", ""),
        "hashtags": settings.get("hashtags", ""),
        "fact": fact,
        "source": source,
        "date": date_text,
        "topic": topic,
    }).strip()
