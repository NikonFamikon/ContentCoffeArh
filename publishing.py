"""Превью для админов и публикация в один или несколько каналов."""
from __future__ import annotations

import html
import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError
from aiogram.types import FSInputFile

from . import db, keyboards, vk
from .config import config

log = logging.getLogger(__name__)
CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096


def local_time(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        moment = datetime.fromisoformat(iso)
        return moment.astimezone(ZoneInfo(config.timezone)).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return iso


def tg_len(text: str) -> int:
    """Telegram считает длину в UTF-16 code units (эмодзи = 2)."""
    return len(text.encode("utf-16-le")) // 2


def plain_text(text: str) -> str:
    cleaned = (text or "").replace("**", "").replace("__", "")
    return cleaned.replace("<", "‹").replace(">", "›").strip()


def compose_text(post: dict[str, Any], signature: str) -> str:
    text = plain_text(post.get("text") or "")
    signature = (signature or "").strip()
    if signature:
        text = f"{text}\n\n{signature}".strip()
    return text


def channel_names(channels: list[dict[str, Any]]) -> str:
    if not channels:
        return "⚠️ каналы не добавлены"
    names = []
    for channel in channels:
        name = f"@{channel['username']}" if channel["username"] else (channel["title"] or channel["chat_id"])
        names.append(html.escape(name))
    return " · ".join(names)


def vk_names(groups: list[dict[str, Any]]) -> str:
    if not groups:
        return "⚠️ сообщества не добавлены"
    return " · ".join(html.escape(vk.group_label(group)) for group in groups)


def destinations(channels: list[dict[str, Any]], vk_groups: list[dict[str, Any]]) -> str:
    lines = []
    if channels:
        lines.append(f"Telegram: {channel_names(channels)}")
    if vk_groups:
        lines.append(f"ВКонтакте: {vk_names(vk_groups)}")
    return "\n".join(lines) or "⚠️ получатели не добавлены"


def render_preview(post: dict[str, Any], signature: str, channels: list[dict[str, Any]],
                   vk_groups: list[dict[str, Any]] = ()) -> str:
    kind = keyboards.KIND_LABELS.get(post.get("kind", "custom"), "Пост")
    parts = [f"<b>{kind} · #{post['id']}</b>",
             f"<b>Куда:</b>\n{destinations(channels, vk_groups)}"]
    if post.get("scheduled_at"):
        parts.append(f"<b>Запланирован:</b> {local_time(post['scheduled_at'])} (МСК)")
    body = compose_text(post, signature)
    parts.append(html.escape(body or "(текст пуст)"))
    return "\n\n".join(parts)


async def send_preview(bot: Bot, admin_id: int, post: dict[str, Any],
                       markup=None, signature: str | None = None) -> None:
    if signature is None:
        signature = await db.get_setting("signature")
    channels = await db.channels_for_kind(post["kind"])
    vk_groups = await db.vk_groups_for_kind(post["kind"])
    caption = render_preview(post, signature, channels, vk_groups)
    image = post.get("image_path")
    if markup is None:
        markup = keyboards.post_actions(post, keyboards.review_token(post, signature))
    else:
        markup = keyboards.reviewed_actions(markup, post, signature)
    has_photo = bool(image and Path(image).is_file())
    if markup:
        for row in markup.inline_keyboard:
            for button in row:
                if button.callback_data and button.callback_data.startswith("addphoto:"):
                    button.text = "📷 Заменить фото" if has_photo else "📷 Добавить фото"
    if has_photo:
        long_caption = tg_len(caption) > CAPTION_LIMIT
        photo_caption = f"{keyboards.KIND_LABELS.get(post['kind'], 'Пост')} #{post['id']} — текст следующим сообщением ↓" if long_caption else caption
        await bot.send_photo(
            chat_id=admin_id, photo=FSInputFile(image), caption=photo_caption,
            parse_mode="HTML", reply_markup=markup,
        )
        if long_caption:
            await bot.send_message(admin_id, caption, parse_mode="HTML")
    else:
        await bot.send_message(admin_id, caption, parse_mode="HTML", reply_markup=markup)


def describe_result(post: dict[str, Any], result: dict[str, Any]) -> str:
    if result.get("reason"):
        return f"⚠️ Пост #{post['id']}: {result['reason']}"
    sent = result.get("sent", 0)
    vk_sent = result.get("vk_sent", 0)
    lines = []
    for warning in result.get("warnings", []):
        lines.append(f"⚠️ {html.escape(str(warning)[:300])}")
    if sent or vk_sent:
        lines.append(f"✅ Пост #{post['id']} опубликован: "
                     f"Telegram — {sent} · ВКонтакте — {vk_sent}.")
    else:
        lines.append(f"⚠️ Пост #{post['id']} не опубликован.")
    for name, error in result.get("errors", []):
        lines.append(f"⚠️ {html.escape(name)}: {html.escape(str(error)[:200])}")
    if result.get("unknown"):
        lines.append("❔ Часть отправок с неизвестным результатом — проверьте каналы и стену вручную.")
    return "\n".join(lines)


async def publish(bot: Bot, post: dict[str, Any]) -> dict[str, Any]:
    """Атомарно публикует пост в Telegram-каналы и на стены сообществ ВКонтакте."""
    if not await db.claim_post(post["id"]):
        return {"sent": 0, "vk_sent": 0, "errors": [], "warnings": [], "unknown": 0,
                "reason": "Пост уже опубликован или публикуется."}
    fresh = await db.get_post(post["id"])
    if not fresh:
        return {"sent": 0, "vk_sent": 0, "errors": [], "warnings": [], "unknown": 0,
                "reason": "Пост не найден."}
    targets = await db.channels_for_kind(fresh["kind"])
    vk_targets = await db.vk_groups_for_kind(fresh["kind"])
    if not targets and not vk_targets:
        await db.update_post(fresh["id"], status="draft", error="Нет получателей для публикации")
        return {"sent": 0, "vk_sent": 0, "errors": [], "warnings": [], "unknown": 0,
                "reason": "Добавьте Telegram-канал или сообщество ВКонтакте в админ-панели."}

    signature = await db.get_setting("signature")
    text = compose_text(fresh, signature)
    image_path = fresh.get("image_path")
    image = image_path if image_path and Path(image_path).is_file() else None
    missing_image = bool(image_path) and image is None
    if not text:
        await db.update_post(fresh["id"], status="draft", error="Пустой текст")
        return {"sent": 0, "vk_sent": 0, "errors": [], "warnings": [], "unknown": 0,
                "reason": "Текст поста пуст."}
    if targets and image and tg_len(text) > CAPTION_LIMIT:
        await db.update_post(fresh["id"], status="draft", error="Текст длиннее 1024 символов для фото")
        return {"sent": 0, "vk_sent": 0, "errors": [], "warnings": [], "unknown": 0,
                "reason": f"Текст с подписью длиннее {CAPTION_LIMIT} символов. Сократите текст или уберите фото."}
    if targets and not image and tg_len(text) > TEXT_LIMIT:
        await db.update_post(fresh["id"], status="draft", error="Текст длиннее 4096 символов")
        return {"sent": 0, "vk_sent": 0, "errors": [], "warnings": [], "unknown": 0,
                "reason": "Текст длиннее 4096 символов."}
    if vk_targets and len(text) > vk.MAX_TEXT:
        await db.update_post(fresh["id"], status="draft", error="Текст длиннее лимита ВКонтакте")
        return {"sent": 0, "vk_sent": 0, "errors": [], "warnings": [], "unknown": 0,
                "reason": f"Текст длиннее {vk.MAX_TEXT} символов — ВКонтакте его не примет."}

    sent = 0
    vk_sent = 0
    errors: list[tuple[str, str]] = []
    warnings: list[str] = []
    unknown = 0
    if missing_image:
        warnings.append("Фото не найдено на диске — пост публикуется без картинки.")
    for channel in targets:
        chat_id = channel["chat_id"]
        name = f"@{channel['username']}" if channel["username"] else channel["title"] or chat_id
        try:
            if image:
                message = await bot.send_photo(
                    chat_id=chat_id, photo=FSInputFile(image), caption=text, parse_mode=None,
                )
            else:
                message = await bot.send_message(chat_id=chat_id, text=text, parse_mode=None)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            is_network = isinstance(exc, TelegramNetworkError)
            is_api = isinstance(exc, TelegramAPIError)
            if is_network or not is_api:
                unknown += 1
            await db.save_delivery(fresh["id"], chat_id, None,
                                   "unknown" if is_network or not is_api else "failed", error)
            errors.append((name, error))
            log.warning("Ошибка публикации #%s в %s: %s", fresh["id"], chat_id, error)
            continue
        sent += 1
        await db.save_delivery(fresh["id"], chat_id, message.message_id, "ok")

    for group in vk_targets:
        name = f"ВК «{vk.group_label(group)}»"
        delivery_key = f"vk:{group['group_id']}"
        try:
            outcome = await vk.publish_post(group, text, image)
        except Exception as exc:
            transient = bool(getattr(exc, "transient", False))
            error = str(exc)[:500]
            if transient:
                unknown += 1
            await db.save_delivery(fresh["id"], delivery_key, None,
                                   "unknown" if transient else "failed", error)
            errors.append((name, error))
            log.warning("Ошибка публикации #%s в %s: %s", fresh["id"], name, error)
            continue
        vk_sent += 1
        await db.save_delivery(fresh["id"], delivery_key, outcome.get("post_id"), "ok")
        if outcome.get("warning"):
            warnings.append(f"{name}: {outcome['warning']}")

    if sent or vk_sent:
        parts = []
        if errors:
            parts.append("Не все получатели: " + "; ".join(
                f"{name}: {error[:120]}" for name, error in errors
            ))
        if warnings:
            parts.append("Предупреждения: " + "; ".join(warnings))
        summary = " | ".join(parts)
        await db.update_post(fresh["id"], status="published", published_at=db.utcnow(),
                             error=summary[:500], scheduled_at=None)
        await db.log_action(fresh["id"], "published",
                            {"sent": sent, "vk_sent": vk_sent, "errors": len(errors),
                             "warnings": len(warnings)})
    else:
        status = "unknown" if unknown else "failed"
        summary = "; ".join(f"{name}: {error[:120]}" for name, error in errors)
        await db.update_post(fresh["id"], status=status, error=summary[:500])
        await db.log_action(fresh["id"], "publish_failed", {"error": summary[:500]})
    return {"sent": sent, "vk_sent": vk_sent, "errors": errors,
            "warnings": warnings, "unknown": unknown}



