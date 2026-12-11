"""Интеграционный сценарий бота на фейковой Telegram-сессии (без сети).

Проверяет меню, админку, каналы, админов, нейросеть, шаблоны, фото,
публикацию в канал и планировщик.
Запуск: python -X utf8 tests/test_flow.py
"""
from __future__ import annotations

import asyncio
import io
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.methods import (
    AnswerCallbackQuery, EditMessageText, GetChat, GetChatMember, GetMe, SendMessage, SendPhoto,
)
from aiogram.types import (
    CallbackQuery, Chat, Message, MessageOriginChannel, MessageOriginUser,
    PhotoSize, Update, User,
)

from app import (  # noqa: E402
    db, generation, handlers, keyboards, knowledge, llm, publishing, scheduler, vk,
)
from app.config import config  # noqa: E402

TZ = ZoneInfo("Europe/Moscow")
ADMIN_ID = 5508131073
CHANNEL_CHAT_ID = -1007770001111


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list = []
        self.message_id = 100

    async def make_request(self, bot: Bot, method, timeout=None):
        self.calls.append(method)
        self.message_id += 1
        if isinstance(method, GetMe):
            return User(id=9075519337, is_bot=True, first_name="1638",
                        username="arhcoffee1638_bot").as_(bot)
        if isinstance(method, GetChat):
            ref = method.chat_id
            chat_id = int(ref) if str(ref).lstrip("-").isdigit() else CHANNEL_CHAT_ID
            return Chat(id=chat_id, type="channel", title="Канал 1638", username="kanal1638")
        if isinstance(method, GetChatMember):
            return SimpleNamespace(status="administrator", can_post_messages=True)
        if isinstance(method, AnswerCallbackQuery):
            return True
        if isinstance(method, (SendMessage, SendPhoto)):
            raw = getattr(method, "chat_id", ADMIN_ID)
            chat_id = int(raw) if str(raw).lstrip("-").isdigit() else ADMIN_ID
            result = Message(
                message_id=self.message_id,
                date=datetime.now(TZ),
                chat=Chat(id=chat_id, type="private" if chat_id > 0 else "channel"),
                text=getattr(method, "caption", None) or getattr(method, "text", "ok"),
            )
            return result.as_(bot)
        return True

    async def stream_content(self, *args, **kwargs):  # pragma: no cover
        yield b""

    async def close(self) -> None:
        return None


def make_message(update_id: int, text: str | None = None, *,
                 from_id: int = ADMIN_ID, chat_id: int = ADMIN_ID,
                 photo: bool = False, forward=None) -> Message:
    payload: dict = {}
    if text is not None:
        payload["text"] = text
    if photo:
        payload["photo"] = [PhotoSize(file_id="photo", file_unique_id="u",
                                      width=800, height=800, file_size=1000)]
    if forward is not None:
        payload["forward_origin"] = forward
    return Message(
        message_id=update_id,
        date=datetime.now(TZ),
        chat=Chat(id=chat_id, type="private"),
        from_user=User(id=from_id, is_bot=False, first_name="Админ"),
        **payload,
    )


async def feed(dp: Dispatcher, bot: Bot, update_id: int, text: str = "", *,
               from_id: int = ADMIN_ID, photo: bool = False, forward=None) -> None:
    message = make_message(update_id, text or None, from_id=from_id, photo=photo, forward=forward)
    await dp.feed_update(bot, Update(update_id=update_id, message=message))


async def feed_cb(dp: Dispatcher, bot: Bot, update_id: int, data: str,
                  from_id: int = ADMIN_ID) -> None:
    message = make_message(update_id, "x").as_(bot)
    callback = CallbackQuery(
        id=f"cb{update_id}", from_user=User(id=from_id, is_bot=False, first_name="Админ"),
        chat_instance="ci", data=data, message=message,
    )
    await dp.feed_update(bot, Update(update_id=update_id, callback_query=callback))


def jpeg_bytes() -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (640, 640), "#6b4423").save(buffer, format="JPEG")
    return buffer.getvalue()


def last_send(calls: list):
    return next((c for c in reversed(calls) if isinstance(c, (SendMessage, SendPhoto))), None)


def last_edit(calls: list):
    return next((c for c in reversed(calls) if isinstance(c, EditMessageText)), None)


async def fake_generate(kind: str, *, topic: str = "", instruction: str = "") -> dict:
    return {
        "text": f"Тестовый {kind} пост про {topic or 'кофе'} #кофе",
        "ai_ok": True, "error": "", "fact": "факт", "source": "https://example.test",
    }


async def fake_rewrite(text: str, instruction: str) -> str:
    return f"Переписано: {text[:40]}"


async def main() -> None:
    await db.init_db()
    generation.generate_post = fake_generate
    generation.rewrite_text = fake_rewrite

    session = FakeSession()
    bot = Bot("42:TEST", session=session,
              default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    async def download(file, destination, **kwargs):
        data = b"not an image" if file.file_id == "invalid" else jpeg_bytes()
        if hasattr(destination, "write"):
            destination.write(data)
        else:
            Path(destination).write_bytes(data)

    bot.download = download
    dp = Dispatcher()
    for router in handlers.ROUTERS:
        dp.include_router(router)

    # 1. /start и меню
    await feed(dp, bot, 1, "/start")
    assert any(isinstance(c, SendMessage) for c in session.calls), "нет ответа на /start"
    menus = [c.reply_markup for c in session.calls
             if isinstance(c, SendMessage) and getattr(c.reply_markup, "keyboard", None)]
    assert menus and keyboards.BTN_ADMIN in [b.text for row in menus[0].keyboard for b in row]

    # 2. не-админ не получает доступ
    session.calls.clear()
    await feed(dp, bot, 2, "/start", from_id=1)
    texts = [c.text for c in session.calls if isinstance(c, SendMessage)]
    assert texts and "Доступ запрещён" in texts[0], texts

    # 3. поддержка ведёт на @ezzvac
    session.calls.clear()
    await feed(dp, bot, 3, keyboards.BTN_SUPPORT)
    support = last_send(session.calls)
    assert support is not None
    urls = [b.url for row in support.reply_markup.inline_keyboard for b in row]
    assert "https://t.me/ezzvac" in urls, urls

    # 4. админ-панель
    session.calls.clear()
    await feed(dp, bot, 4, keyboards.BTN_ADMIN)
    panel = last_send(session.calls)
    panel_buttons = [b.callback_data for row in panel.reply_markup.inline_keyboard for b in row]
    assert "adm:channels" in panel_buttons, panel_buttons
    assert "adm:vk" in panel_buttons and "adm:kb" in panel_buttons, panel_buttons

    # 5. добавление канала пересылкой поста
    session.calls.clear()
    await feed_cb(dp, bot, 5, "ch:add")
    origin = MessageOriginChannel(
        type="channel", date=datetime.now(TZ), message_id=9,
        chat=Chat(id=CHANNEL_CHAT_ID, type="channel", title="Канал 1638", username="kanal1638"),
    )
    await feed(dp, bot, 6, photo=True, forward=origin)
    channels = await db.list_channels()
    assert len(channels) == 1, channels
    assert channels[0]["chat_id"] == str(CHANNEL_CHAT_ID)
    assert channels[0]["username"] == "kanal1638"
    channel_db_id = channels[0]["id"]

    # 6. переключатели канала
    await feed_cb(dp, bot, 7, f"ch:morning:{channel_db_id}")
    assert (await db.list_channels())[0]["morning"] == 0
    await feed_cb(dp, bot, 8, f"ch:morning:{channel_db_id}")
    assert (await db.list_channels())[0]["morning"] == 1

    # 7. добавление и удаление админа
    await feed_cb(dp, bot, 9, "adm:add")
    await feed(dp, bot, 10, "777777")
    added = await db.get_admin(777777)
    assert added and added["is_owner"] == 0, added
    await feed_cb(dp, bot, 11, "adm:del:777777")
    await feed_cb(dp, bot, 12, "adm:delok:777777")
    assert await db.get_admin(777777) is None

    # 8. нейросеть: провайдер, модель, ключ, лимит
    await feed_cb(dp, bot, 13, "llm:set:openai")
    assert await db.get_setting("llm_provider") == "openai"
    assert "openai.com" in await db.get_setting("llm_base_url")
    await feed_cb(dp, bot, 14, "llm:set:deepseek")
    assert await db.get_setting("llm_provider") == "deepseek"
    await feed_cb(dp, bot, 15, "llm:model")
    await feed(dp, bot, 16, "deepseek-reasoner")
    assert await db.get_setting("llm_model") == "deepseek-reasoner"
    await feed_cb(dp, bot, 17, "llm:tokens")
    await feed(dp, bot, 18, "500")
    assert await db.get_setting("llm_max_tokens") == "500"
    await feed_cb(dp, bot, 19, "llm:key")
    await feed(dp, bot, 20, "sk-test-1234567890")
    assert await db.get_setting("llm_api_key") == "sk-test-1234567890"
    # вернуть рабочую модель для дальнейших тестов
    await feed_cb(dp, bot, 21, "llm:model")
    await feed(dp, bot, 22, "deepseek-chat")

    # 9. шаблоны и бренд
    await feed_cb(dp, bot, 23, "tpl:edit:morning")
    await feed(dp, bot, 24, "Новый утренний шаблон: доброе утро от «{brand}», {date}.")
    assert "Новый утренний" in await db.get_setting("morning_template")
    await feed_cb(dp, bot, 25, "tpl:reset")
    assert (await db.get_setting("morning_template")).startswith("Напиши утренний пост")
    await feed_cb(dp, bot, 26, "brand:signature")
    await feed(dp, bot, 27, "— кофейня 1638")
    assert await db.get_setting("signature") == "— кофейня 1638"
    await db.set_setting("signature", "")
    await feed_cb(dp, bot, 28, "sch:morning")
    await feed_cb(dp, bot, 29, "time:morning:09:30")
    assert await db.get_setting("morning_time") == "09:30"

    # 9.5 база знаний: загрузка материала и вопрос по нему
    session.calls.clear()
    await feed_cb(dp, bot, 500, "adm:kb")
    kb_panel = last_edit(session.calls)
    kb_buttons = [b.callback_data for row in kb_panel.reply_markup.inline_keyboard for b in row]
    assert "kb:add" in kb_buttons and "kb:ask" in kb_buttons, kb_buttons

    await feed_cb(dp, bot, 501, "kb:add")
    await feed(dp, bot, 502, "Меню 1638: раф готовят со сливками и сахаром. "
                             "Капучино — эспрессо с горячим молоком.")
    materials = await db.list_materials()
    assert materials and materials[0]["title"].startswith("Меню"), materials
    assert (await knowledge.stats())["chunks"] >= 1

    captured: dict[str, str] = {}
    original_chat = llm.chat

    async def fake_chat(system: str, user: str, **kwargs) -> str:
        captured["system"] = system
        captured["user"] = user
        return "Раф готовят со сливками."

    llm.chat = fake_chat
    try:
        session.calls.clear()
        await feed_cb(dp, bot, 503, "kb:ask")
        await feed(dp, bot, 504, "Из чего готовят раф?")
    finally:
        llm.chat = original_chat
    answers = [c.text for c in session.calls if isinstance(c, SendMessage)]
    assert any("сливк" in text for text in answers), answers
    assert "Материалы базы знаний" in captured.get("user", ""), captured
    assert "раф" in captured.get("user", "").lower(), captured

    # 9.6 ВКонтакте: токен и добавление сообщества
    session.calls.clear()
    await feed_cb(dp, bot, 505, "adm:vk")
    vk_panel = last_edit(session.calls)
    vk_buttons = [b.callback_data for row in vk_panel.reply_markup.inline_keyboard for b in row]
    assert "vk:token" in vk_buttons and "vk:add" in vk_buttons, vk_buttons

    await feed_cb(dp, bot, 506, "vk:token")
    original_detect = vk.detect_token_type

    async def fake_detect(token: str | None = None, version: str | None = None) -> str:
        return "user"

    vk.detect_token_type = fake_detect
    try:
        await feed(dp, bot, 507, "vk-test-token-1234567890")
    finally:
        vk.detect_token_type = original_detect
    assert await db.get_setting("vk_token") == "vk-test-token-1234567890"
    assert await db.get_setting("vk_token_kind") == "user"

    original_resolve = vk.resolve_group

    async def fake_resolve(ref: str, **kwargs) -> dict:
        return {"group_id": 123456, "name": "Кофейня 1638", "screen_name": "coffee1638",
                "is_admin": True, "can_post": 1}

    vk.resolve_group = fake_resolve
    try:
        await feed_cb(dp, bot, 508, "vk:add")
        await feed(dp, bot, 509, "https://vk.com/club123456")
    finally:
        vk.resolve_group = original_resolve
    vk_groups = await db.list_vk_groups()
    assert vk_groups and vk_groups[0]["group_id"] == 123456, vk_groups
    assert vk_groups[0]["enabled"] == 1

    vk_calls: list[dict] = []
    original_vk_publish = vk.publish_post

    async def fake_vk_publish(group: dict, text: str, image_path: str | None = None,
                              **kwargs) -> dict:
        vk_calls.append({"group": group, "text": text, "image": image_path})
        return {"post_id": 777, "url": "https://vk.com/wall-123456_777", "warning": ""}

    vk.publish_post = fake_vk_publish

    # 10. новый пост и фото
    await feed(dp, bot, 30, keyboards.BTN_NEW)
    picker = last_send(session.calls)
    assert picker and [b.callback_data for row in picker.reply_markup.inline_keyboard for b in row] == [
        "new:morning", "new:fact", "new:custom"
    ], picker
    await feed_cb(dp, bot, 300, "new:morning")
    assert (await db.list_posts(limit=1))[0]["kind"] == "morning"
    await feed_cb(dp, bot, 301, "new:fact")
    assert (await db.list_posts(limit=1))[0]["kind"] == "fact"
    await feed_cb(dp, bot, 302, "new:custom")
    await feed(dp, bot, 31, "осенний раф")
    posts = await db.list_posts(limit=1)
    assert posts and posts[0]["status"] == "draft" and posts[0]["kind"] == "custom", posts
    post = posts[0]
    assert any(isinstance(c, SendMessage) for c in session.calls), "нет превью"
    token = keyboards.review_token(post, "")
    await feed_cb(dp, bot, 32, f"addphoto:{post['id']}:{token}")
    await feed(dp, bot, 33, photo=True)
    post = await db.get_post(post["id"])
    assert post["image_path"] and Path(post["image_path"]).is_file(), post
    assert any(isinstance(c, SendPhoto) for c in session.calls), "нет превью с фото"
    token = keyboards.review_token(post, "")

    # 11. публикация в канал и ВКонтакте
    session.calls.clear()
    await feed_cb(dp, bot, 34, f"pub:{post['id']}:{token}")
    post = await db.get_post(post["id"])
    assert post["status"] == "published", post
    sends = [c for c in session.calls if isinstance(c, SendPhoto)]
    assert sends and str(sends[-1].chat_id) == str(CHANNEL_CHAT_ID), sends
    assert await db.list_channels(), "канал исчез"
    assert vk_calls and vk_calls[-1]["image"], vk_calls
    assert vk_calls[-1]["text"].strip(), vk_calls
    deliveries = await db.stats()
    assert deliveries["delivered"] >= 2, deliveries

    # 12. планирование и публикация по расписанию (без фото)
    await feed(dp, bot, 35, keyboards.BTN_NEW)
    await feed_cb(dp, bot, 385, "new:custom")
    await feed(dp, bot, 36, "десерт к кофе")
    post2 = (await db.list_posts(limit=1))[0]
    token2 = keyboards.review_token(post2, "")
    await feed_cb(dp, bot, 37, f"schn:{post2['id']}:1h:{token2}")
    post2 = await db.get_post(post2["id"])
    assert post2["status"] == "approved" and post2["scheduled_at"], post2
    await db.update_post(post2["id"], scheduled_at=db.utcnow())
    await publishing.publish(bot, await db.get_post(post2["id"]))
    post2 = await db.get_post(post2["id"])
    assert post2["status"] == "published", post2
    channel_msgs = [c for c in session.calls
                    if isinstance(c, SendMessage) and str(c.chat_id) == str(CHANNEL_CHAT_ID)]
    assert channel_msgs, "текстовый пост не ушёл в канал"

    # 13. автопилот создаёт утренний черновик и не дублирует слот
    now = scheduler.now_local()
    past = (now - timedelta(minutes=5)).strftime("%H:%M")
    future = (now + timedelta(hours=2)).strftime("%H:%M")
    await db.set_setting("morning_time", past)
    await db.set_setting("fact_time", future)
    await db.set_setting("autopilot", "1")
    created = await scheduler.autopilot_tick(bot)
    assert len(created) == 1, created
    drafts = await db.list_posts(limit=5)
    assert any(p["kind"] == "morning" and p["status"] == "draft" for p in drafts), drafts
    assert await scheduler.autopilot_tick(bot) == []

    # 14. очередь и статус
    session.calls.clear()
    await feed(dp, bot, 38, keyboards.BTN_QUEUE)
    queue = last_send(session.calls)
    assert queue and queue.reply_markup, "нет списка постов"
    await feed(dp, bot, 39, "/status")
    status = last_send(session.calls)
    assert status and "DeepSeek" in status.text, status

    # 15. не-админ не открывает админку
    session.calls.clear()
    await feed(dp, bot, 40, keyboards.BTN_ADMIN, from_id=1)
    texts = [c.text for c in session.calls if isinstance(c, SendMessage)]
    assert texts and "Доступ запрещён" in texts[0], texts

    # 16. удаление поста
    post3 = (await db.list_posts(limit=1))[0]
    token3 = keyboards.review_token(post3, "")
    await feed_cb(dp, bot, 41, f"del:{post3['id']}:{token3}")
    assert (await db.get_post(post3["id"]))["status"] == "deleted"

    print("ALL FLOW TESTS PASSED")
    print("posts:", len(await db.list_posts(limit=50)), "channels:", len(await db.list_channels()))


if __name__ == "__main__":
    run_dir = Path(__file__).resolve().parent / "tmp" / f"flow_{uuid4().hex[:8]}"
    run_dir.mkdir(parents=True, exist_ok=True)
    config.db_path = run_dir / "test.sqlite3"
    config.media_dir = run_dir / "media"
    config.admin_ids = (ADMIN_ID,)
    config.channel_id = ""
    asyncio.run(main())
