"""Черновики: создание, фото, правка, публикация и планирование."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from PIL import Image

from .. import access, db, generation, keyboards, publishing, scheduler
from ..config import config

log = logging.getLogger(__name__)
router = Router(name="posts")
ACTIVE_STATUSES = {"draft", "approved", "failed", "unknown"}
MAX_PHOTO_BYTES = 15 * 1024 * 1024


class PostStates(StatesGroup):
    topic = State()
    edit_text = State()
    rewrite = State()
    photo = State()
    schedule_time = State()


class PhotoError(Exception):
    pass


async def guard_message(message: Message) -> bool:
    if await access.is_admin(message.from_user.id):
        return True
    await message.answer("⛔️ Доступ запрещён.", reply_markup=keyboards.support_inline())
    return False


async def guard_callback(callback: CallbackQuery) -> bool:
    if await access.is_admin(callback.from_user.id):
        return True
    await callback.answer("Нет доступа", show_alert=True)
    return False


def fallback_note(result: dict) -> str:
    if result.get("ai_ok"):
        return ""
    return ("⚠️ Нейросеть не ответила: " + (result.get("error") or "")[:160] +
            "\nОтправлен резервный текст — проверьте перед публикацией.")


async def create_and_send(bot, message: Message, kind: str, topic: str = "") -> None:
    progress = await message.answer("⏳ Генерирую текст…")
    try:
        post, result = await scheduler.generate_draft(kind, topic=topic)
    except Exception as exc:
        log.exception("Ошибка генерации")
        await progress.edit_text(f"⚠️ Не удалось создать пост: {str(exc)[:200]}")
        return
    try:
        await progress.delete()
    except Exception:
        pass
    await scheduler.send_drafts(bot, post, note=fallback_note(result))


async def load_action_post(callback: CallbackQuery) -> dict | None:
    parts = (callback.data or "").split(":")
    try:
        post_id = int(parts[1])
    except (IndexError, ValueError):
        await callback.answer("Некорректная кнопка", show_alert=True)
        return None
    post = await db.get_post(post_id)
    if not post:
        await callback.answer("Пост не найден", show_alert=True)
        return None
    token = parts[-1]
    signature = await db.get_setting("signature")
    if token != keyboards.review_token(post, signature):
        await callback.answer("Кнопка устарела: пост уже изменили. Откройте «Мои посты».", show_alert=True)
        return None
    if post["status"] not in ACTIVE_STATUSES:
        await callback.answer(f"Пост уже {db.status_label(post['status'])} — действие недоступно.", show_alert=True)
        return None
    return post


async def schedule_post(post_id: int, when_local: datetime) -> dict:
    post = await db.get_post(post_id)
    if not post:
        raise ValueError("Пост не найден.")
    if when_local <= scheduler.now_local():
        raise ValueError("Это время уже прошло — выберите будущее.")
    if not await db.has_publish_target(post["kind"]):
        raise ValueError("Сначала добавьте канал или сообщество ВКонтакте в админ-панели.")
    await db.update_post(post_id, status="approved", scheduled_at=scheduler.to_utc_iso(when_local), error=None)
    await db.log_action(post_id, "scheduled", {"at": scheduler.to_utc_iso(when_local)})
    fresh = await db.get_post(post_id)
    assert fresh is not None
    return fresh


def parse_when(raw: str) -> datetime:
    now = scheduler.now_local()
    raw = (raw or "").strip()
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y %H.%M", "%d.%m %H:%M", "%d.%m %H.%M", "%H:%M", "%H.%M"):
        try:
            moment = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        if "%Y" not in fmt:
            moment = moment.replace(year=now.year)
        if "%d" not in fmt:
            moment = now.replace(hour=moment.hour, minute=moment.minute)
        moment = moment.replace(second=0, microsecond=0)
        if moment <= now:
            raise ValueError("Это время уже прошло — выберите будущее.")
        return moment
    raise ValueError("Не понял время. Примеры: <code>18:30</code>, <code>12.12 18:30</code>, "
                     "<code>12.12.2026 18:30</code>.")


# --------------------------------- создание --------------------------------
@router.message(F.text == keyboards.BTN_NEW)
@router.message(Command("new"))
async def new_post(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    await state.clear()
    await message.answer(
        "✍️ <b>Новый пост</b>\n\n"
        "Что подготовить? Выберите вариант — текст сгенерирую сразу, без лишних вопросов.",
        reply_markup=keyboards.new_post_kinds(),
    )


@router.callback_query(F.data.startswith("new:"))
async def new_post_kind(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard_callback(callback):
        return
    kind = (callback.data or "").split(":")[1]
    if kind not in ("morning", "fact", "custom"):
        await callback.answer("Неизвестный вариант", show_alert=True)
        return
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    if kind == "custom":
        await state.set_state(PostStates.topic)
        await callback.answer()
        await callback.message.answer(
            "✏️ <b>Свой вариант</b>\n\n"
            "Пришлите тему или тезис — например: «осенний раф», «почему капучино любят утром», "
            "«новый чай в меню».\n\n"
            "Напишу черновик и пришлю на согласование.\n"
            "Отмена — /cancel."
        )
        return
    await state.clear()
    await callback.answer("Генерирую…")
    await create_and_send(callback.bot, callback.message, kind)


@router.message(PostStates.topic)
async def topic_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    topic = (message.text or "").strip()
    if len(topic) < 3:
        await message.answer("Слишком коротко. Опишите тему хотя бы тремя символами.")
        return
    if len(topic) > 300:
        await message.answer("Слишком длинно — до 300 символов.")
        return
    await state.clear()
    await create_and_send(message.bot, message, "custom", topic)


@router.message(Command("morning"))
async def morning(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    await state.clear()
    await create_and_send(message.bot, message, "morning")


@router.message(Command("fact"))
async def fact(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    await state.clear()
    await create_and_send(message.bot, message, "fact")


# --------------------------------- очередь ---------------------------------
@router.message(F.text == keyboards.BTN_QUEUE)
async def queue(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    await state.clear()
    posts = await db.list_posts(limit=10, statuses=("draft", "pending", "approved",
                                                     "publishing", "failed", "unknown", "published"))
    if not posts:
        await message.answer("📋 Постов пока нет. Нажмите «✍️ Создать пост».")
        return
    lines = ["📋 <b>Последние посты</b>"]
    rows = []
    for post in posts:
        kind = keyboards.KIND_LABELS.get(post["kind"], "Пост")
        preview = (post["text"] or "").replace("\n", " ")[:70]
        when = ""
        if post["status"] == "approved" and post["scheduled_at"]:
            when = f" · на {scheduler.format_local(post['scheduled_at'])}"
        lines.append(f"\n<b>#{post['id']}</b> · {kind} · {db.status_label(post['status'])}{when}\n{preview}")
        rows.append([InlineKeyboardButton(
            text=f"📄 #{post['id']} · {db.status_label(post['status'])}",
            callback_data=f"view:{post['id']}",
        )])
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("view:"))
async def view_post(callback: CallbackQuery) -> None:
    if not await guard_callback(callback):
        return
    try:
        post_id = int((callback.data or "").split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    post = await db.get_post(post_id)
    if not post:
        await callback.answer("Пост не найден", show_alert=True)
        return
    await callback.answer()
    await publishing.send_preview(callback.bot, callback.from_user.id, post)


# ------------------------------- публикация --------------------------------
@router.callback_query(F.data.startswith("pub:"))
async def publish_now(callback: CallbackQuery) -> None:
    if not await guard_callback(callback):
        return
    post = await load_action_post(callback)
    if not post:
        return
    await callback.answer("Публикую…")
    result = await publishing.publish(callback.bot, post)
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer(publishing.describe_result(post, result))


# ------------------------------- расписание --------------------------------
@router.callback_query(F.data.startswith("schn:"))
async def schedule_action(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard_callback(callback):
        return
    post = await load_action_post(callback)
    if not post:
        return
    parts = (callback.data or "").split(":")
    if len(parts) == 3:
        await callback.answer()
        await callback.message.answer(
            f"🕒 Когда опубликовать пост #{post['id']}?",
            reply_markup=keyboards.schedule_presets(post, keyboards.review_token(
                post, await db.get_setting("signature"))),
        )
        return
    choice = parts[2]
    if choice == "custom":
        await state.set_state(PostStates.schedule_time)
        await state.update_data(post_id=post["id"], token=parts[-1])
        await callback.answer()
        await callback.message.answer(
            "🗓 Пришлите дату и время по Москве.\n"
            "Примеры: <code>18:30</code>, <code>12.12 18:30</code>, <code>12.12.2026 18:30</code>.\n"
            "Отмена — /cancel."
        )
        return
    now = scheduler.now_local()
    if choice == "1h":
        when = now + timedelta(hours=1)
    elif choice == "today":
        when = now.replace(hour=18, minute=0, second=0, microsecond=0)
        if when <= now:
            await callback.answer("18:00 уже прошло — выберите «Завтра 09:00» или своё время.", show_alert=True)
            return
    elif choice == "tomorrow":
        when = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    else:
        await callback.answer("Неизвестный вариант", show_alert=True)
        return
    try:
        fresh = await schedule_post(post["id"], when)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await callback.answer("Запланировано")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer(
        f"🕒 Пост #{fresh['id']} запланирован на <b>{when.strftime('%d.%m.%Y %H:%M')}</b> (МСК).\n"
        "Передумали — откройте «📋 Мои посты» и опубликуйте вручную."
    )


@router.message(PostStates.schedule_time)
async def schedule_time_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    data = await state.get_data()
    post = await db.get_post(int(data.get("post_id", 0)))
    signature = await db.get_setting("signature")
    if not post or data.get("token") != keyboards.review_token(post, signature):
        await state.clear()
        await message.answer("Черновик изменился. Откройте «📋 Мои посты» и попробуйте снова.")
        return
    try:
        when = parse_when(message.text or "")
        fresh = await schedule_post(post["id"], when)
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await state.clear()
    await message.answer(
        f"🕒 Пост #{fresh['id']} запланирован на <b>{when.strftime('%d.%m.%Y %H:%M')}</b> (МСК)."
    )


# --------------------------------- правка ----------------------------------
@router.callback_query(F.data.startswith("edit:"))
async def start_edit(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard_callback(callback):
        return
    post = await load_action_post(callback)
    if not post:
        return
    await state.set_state(PostStates.edit_text)
    await state.update_data(post_id=post["id"], token=(callback.data or "").split(":")[-1])
    await callback.answer()
    await callback.message.answer(
        f"✏️ Пришлите новый текст поста #{post['id']} (до 700 символов).\n"
        "Добавить подпись и хэштеги можно в «Админ-панель → Бренд».\n"
        "Отмена — /cancel."
    )


@router.message(PostStates.edit_text)
async def edit_text_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    data = await state.get_data()
    post = await db.get_post(int(data.get("post_id", 0)))
    signature = await db.get_setting("signature")
    if not post or data.get("token") != keyboards.review_token(post, signature):
        await state.clear()
        await message.answer("Черновик уже изменили. Откройте «📋 Мои посты» заново.")
        return
    text = (message.text or "").strip()
    if not 5 <= len(text) <= 700:
        await message.answer("Нужен текст от 5 до 700 символов. Попробуйте ещё раз.")
        return
    await db.update_post(post["id"], text=text, status="draft", scheduled_at=None, error=None)
    await db.log_action(post["id"], "text_edited")
    await state.clear()
    fresh = await db.get_post(post["id"])
    await message.answer("✅ Текст обновлён.")
    await scheduler.send_drafts(message.bot, fresh)


@router.callback_query(F.data.startswith("rewrite:"))
async def start_rewrite(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard_callback(callback):
        return
    post = await load_action_post(callback)
    if not post:
        return
    await state.set_state(PostStates.rewrite)
    await state.update_data(post_id=post["id"], token=(callback.data or "").split(":")[-1])
    await callback.answer()
    await callback.message.answer(
        "🪄 Что поправить? Например: «короче», «теплее», «добавь приглашение».\n"
        "Отмена — /cancel."
    )


@router.message(PostStates.rewrite)
async def rewrite_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    data = await state.get_data()
    post = await db.get_post(int(data.get("post_id", 0)))
    signature = await db.get_setting("signature")
    if not post or data.get("token") != keyboards.review_token(post, signature):
        await state.clear()
        await message.answer("Черновик уже изменили. Откройте «📋 Мои посты» заново.")
        return
    instruction = (message.text or "").strip()
    if len(instruction) < 2:
        await message.answer("Опишите правку хотя бы двумя символами.")
        return
    progress = await message.answer("⏳ Правлю текст…")
    try:
        new_text = await generation.rewrite_text(post["text"], instruction)
    except Exception as exc:
        await progress.edit_text(f"⚠️ Не удалось: {str(exc)[:200]}")
        return
    await db.update_post(post["id"], text=new_text, status="draft", scheduled_at=None, error=None)
    await db.log_action(post["id"], "rewritten", {"instruction": instruction[:200]})
    await state.clear()
    try:
        await progress.delete()
    except Exception:
        pass
    fresh = await db.get_post(post["id"])
    await message.answer("✅ Готово.")
    await scheduler.send_drafts(message.bot, fresh)


@router.callback_query(F.data.startswith("regen:"))
async def regenerate(callback: CallbackQuery) -> None:
    if not await guard_callback(callback):
        return
    post = await load_action_post(callback)
    if not post:
        return
    await callback.answer("Генерирую новый вариант…")
    try:
        result = await generation.generate_post(post["kind"], topic=post["topic"])
    except Exception as exc:
        await callback.message.answer(f"⚠️ Не удалось: {str(exc)[:200]}")
        return
    await db.update_post(post["id"], text=result["text"], status="draft",
                         scheduled_at=None, error=None)
    await db.log_action(post["id"], "regenerated", {"ai_ok": result["ai_ok"]})
    fresh = await db.get_post(post["id"])
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await scheduler.send_drafts(callback.bot, fresh, note=fallback_note(result))


@router.callback_query(F.data.startswith("del:"))
async def delete_post(callback: CallbackQuery) -> None:
    if not await guard_callback(callback):
        return
    post = await load_action_post(callback)
    if not post:
        return
    await db.update_post(post["id"], status="deleted", scheduled_at=None)
    await db.log_action(post["id"], "deleted", {"by": callback.from_user.id})
    await callback.answer("Удалено")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer(f"🗑 Пост #{post['id']} удалён.")


# ---------------------------------- фото -----------------------------------
@router.callback_query(F.data.startswith("addphoto:"))
async def ask_photo(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard_callback(callback):
        return
    post = await load_action_post(callback)
    if not post:
        return
    token = (callback.data or "").split(":")[-1]
    await state.set_state(PostStates.photo)
    await state.update_data(post_id=post["id"], token=token)
    await callback.answer()
    replaced = "Заменить" if post.get("image_path") else "Добавить"
    await callback.message.answer(
        f"📷 {replaced} фото для поста #{post['id']}.\n"
        "Пришлите картинку файлом или фото (JPEG, PNG, WEBP, до 15 МБ).\n"
        "Отмена — /cancel."
    )


async def save_photo(bot, message: Message, post_id: int) -> str:
    if message.photo:
        file = message.photo[-1]
    elif message.document:
        document = message.document
        if document.file_size and document.file_size > MAX_PHOTO_BYTES:
            raise PhotoError("Файл больше 15 МБ — пришлите картинку поменьше.")
        mime = (document.mime_type or "").lower()
        name = (document.file_name or "").lower()
        if mime and not mime.startswith("image/"):
            raise PhotoError("Это не изображение. Нужен JPEG, PNG или WEBP.")
        if not mime and not name.endswith((".jpg", ".jpeg", ".png", ".webp")):
            raise PhotoError("Это не изображение. Нужен JPEG, PNG или WEBP.")
        file = document
    else:
        raise PhotoError("Пришлите картинку файлом или фото.")
    media_dir = Path(config.media_dir)
    media_dir.mkdir(parents=True, exist_ok=True)
    tmp = media_dir / f"incoming_{uuid4().hex}.bin"
    path = media_dir / f"post_{post_id}_{uuid4().hex[:8]}.jpg"
    try:
        await bot.download(file, destination=tmp)
        with Image.open(tmp) as image:
            image = image.convert("RGB")
            image.thumbnail((2000, 2000))
            image.save(path, "JPEG", quality=90)
    except Exception as exc:
        raise PhotoError("Не удалось прочитать изображение. Попробуйте JPEG или PNG.") from exc
    finally:
        tmp.unlink(missing_ok=True)
    if not path.exists():
        raise PhotoError("Не удалось сохранить изображение.")
    return str(path)


@router.message(PostStates.photo, F.photo | F.document)
async def photo_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    data = await state.get_data()
    post = await db.get_post(int(data.get("post_id", 0)))
    signature = await db.get_setting("signature")
    if not post or data.get("token") != keyboards.review_token(post, signature):
        await state.clear()
        await message.answer("Черновик уже изменили. Откройте «📋 Мои посты» и добавьте фото заново.")
        return
    try:
        path = await save_photo(message.bot, message, post["id"])
    except PhotoError as exc:
        await message.answer(f"⚠️ {exc}")
        return
    old = post.get("image_path")
    await db.update_post(post["id"], image_path=path, status="draft", scheduled_at=None, error=None)
    await db.log_action(post["id"], "photo_added")
    if old and old != path:
        try:
            Path(old).unlink(missing_ok=True)
        except OSError:
            pass
    await state.clear()
    await message.answer("✅ Фото прикреплено.")
    fresh = await db.get_post(post["id"])
    await scheduler.send_drafts(message.bot, fresh)


@router.message(StateFilter(None), F.photo | F.document)
async def photo_without_post(message: Message) -> None:
    if not await access.is_admin(message.from_user.id):
        return
    await message.answer(
        "📷 Чтобы прикрепить фото, откройте «📋 Мои посты» → пост → «📷 Добавить фото»."
    )
