"""Ежедневные черновики и публикация запланированных постов."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot

from . import access, db, generation, keyboards, publishing
from .config import config

log = logging.getLogger(__name__)
TZ = ZoneInfo(config.timezone)
GRACE = timedelta(minutes=90)


def now_local() -> datetime:
    return datetime.now(TZ)


def to_utc_iso(dt_local: datetime) -> str:
    return dt_local.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds")


def from_utc_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).astimezone(TZ)
    except ValueError:
        return None


def parse_hhmm(raw: str) -> tuple[int, int] | None:
    try:
        hh, mm = map(int, (raw or "").strip().replace(".", ":").split(":"))
    except ValueError:
        return None
    if 0 <= hh < 24 and 0 <= mm < 60:
        return hh, mm
    return None


async def notify_admins(bot: Bot, text: str) -> None:
    for admin_id in await access.admin_ids():
        try:
            await bot.send_message(admin_id, text, parse_mode="HTML")
        except Exception:
            log.exception("Не удалось уведомить администратора %s", admin_id)


async def generate_draft(kind: str, *, topic: str = "") -> tuple[dict, dict]:
    result = await generation.generate_post(kind, topic=topic)
    default_topic = {"morning": "утренний пост", "fact": "факт дня"}.get(kind, topic)
    post_id = await db.create_post(text=result["text"], kind=kind, topic=topic or default_topic)
    await db.log_action(post_id, "generated", {
        "kind": kind, "ai_ok": result["ai_ok"], "error": result["error"],
    })
    post = await db.get_post(post_id)
    assert post is not None
    return post, result


async def send_drafts(bot: Bot, post: dict, note: str = "") -> None:
    signature = await db.get_setting("signature")
    markup = keyboards.post_actions(post, keyboards.review_token(post, signature))
    for admin_id in await access.admin_ids():
        try:
            await publishing.send_preview(bot, admin_id, post, markup, signature=signature)
        except Exception:
            log.exception("Не удалось отправить черновик администратору %s", admin_id)
    if note:
        await notify_admins(bot, note)


async def autopilot_tick(bot: Bot) -> list[int]:
    settings = await db.get_settings(["autopilot", "morning_time", "fact_time"])
    if settings.get("autopilot") != "1":
        return []
    local = now_local()
    created: list[int] = []
    for kind, key in (("morning", "morning_time"), ("fact", "fact_time")):
        hhmm = parse_hhmm(settings.get(key, ""))
        if not hhmm:
            continue
        scheduled = local.replace(hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0)
        if scheduled > local:
            continue
        slot = f"{local.date().isoformat()}:{kind}"
        if not await db.claim_slot(slot):
            continue
        try:
            if local - scheduled > GRACE:
                await db.log_action(None, "slot_missed", {"slot": slot})
                await db.finish_slot(slot, None)
                continue
            post, result = await generate_draft(kind)
            note = ""
            if not result.get("ai_ok"):
                note = ("⚠️ Нейросеть не ответила: " + result.get("error", "")[:160] +
                        "\nОтправлен резервный текст — проверьте перед публикацией.")
            await send_drafts(bot, post, note=note)
            created.append(post["id"])
            await db.finish_slot(slot, post["id"])
        except Exception as exc:
            log.exception("Не удалось подготовить пост по расписанию")
            await notify_admins(bot, f"⚠️ Не удалось подготовить пост: {str(exc)[:200]}")
            await db.finish_slot(slot, None)
    return created


async def publish_due(bot: Bot) -> None:
    for post in await db.due_posts(db.utcnow()):
        result = await publishing.publish(bot, post)
        await notify_admins(bot, publishing.describe_result(post, result))


async def tick(bot: Bot) -> None:
    try:
        await publish_due(bot)
    except Exception:
        log.exception("Ошибка публикации запланированных постов")
    try:
        await autopilot_tick(bot)
    except Exception:
        log.exception("Ошибка автопостинга")


async def scheduler_loop(bot: Bot) -> None:
    while True:
        await tick(bot)
        await asyncio.sleep(20)


def next_run_text(settings: dict[str, str]) -> str:
    if settings.get("autopilot") != "1":
        return "выключен"
    local = now_local()
    items = []
    for label, key in (("утро", "morning_time"), ("факт", "fact_time")):
        hhmm = parse_hhmm(settings.get(key, ""))
        if not hhmm:
            continue
        moment = local.replace(hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0)
        if moment <= local:
            moment += timedelta(days=1)
        items.append(f"{label} {moment.strftime('%d.%m %H:%M')}")
    return " · ".join(items) or "время не задано"


def format_local(value: str | None) -> str:
    moment = from_utc_iso(value)
    return moment.strftime("%d.%m.%Y %H:%M") if moment else "—"
