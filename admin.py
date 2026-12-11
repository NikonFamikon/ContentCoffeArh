"""Админ-панель: каналы, ВКонтакте, админы, нейросеть, база знаний, шаблоны, бренд."""
from __future__ import annotations

import html
from io import BytesIO
from pathlib import Path

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    MessageOriginChannel,
    MessageOriginUser,
)

from .. import access, db, generation, keyboards, knowledge, llm, scheduler, templates, vk
from ..config import config

router = Router(name="admin")


class AdminStates(StatesGroup):
    admin_add = State()
    channel_add = State()
    llm_model = State()
    llm_base = State()
    llm_key = State()
    llm_tokens = State()
    brand_value = State()
    template_edit = State()
    morning_time = State()
    fact_time = State()
    vk_add = State()
    vk_token = State()
    kb_add = State()
    kb_ask = State()


BRAND_FIELDS = [
    ("brand_name", "🏷 Название"),
    ("brand_tone", "🎭 Тон"),
    ("brand_facts", "📌 Факты"),
    ("default_cta", "👋 Приглашение"),
    ("hashtags", "#️⃣ Хэштеги"),
    ("signature", "✍️ Подпись"),
]


async def guard(callback: CallbackQuery) -> bool:
    if await access.is_admin(callback.from_user.id):
        return True
    await callback.answer("Нет доступа", show_alert=True)
    return False


async def guard_message(message: Message) -> bool:
    if await access.is_admin(message.from_user.id):
        return True
    await message.answer("⛔️ Доступ запрещён.")
    return False


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await callback.message.edit_text(text, reply_markup=markup, parse_mode="HTML")
    except Exception:
        pass


async def send(message: Message, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    await message.answer(text, reply_markup=markup)


# ------------------------------- рендеры -----------------------------------
async def render_panel() -> tuple[str, InlineKeyboardMarkup]:
    settings = await db.get_settings()
    stats = await db.stats()
    cfg = await llm.get_llm()
    stats["admins"] = len(await access.admin_ids())
    text = (
        "🛠 <b>Админ-панель</b>\n\n"
        f"📢 Каналов: <b>{stats['channels']}</b> · "
        f"📘 Сообществ ВК: <b>{stats.get('vk_groups', 0)}</b> · "
        f"👥 Админов: <b>{stats['admins']}</b>\n"
        f"📚 Материалов в базе знаний: <b>{stats.get('materials', 0)}</b>\n"
        f"🧠 ИИ: <b>{llm.provider_label(cfg['provider'])}</b> · {html.escape(cfg['model'])}\n"
        f"🕗 Автопостинг: <b>{'вкл' if settings.get('autopilot') == '1' else 'выкл'}</b> · "
        f"{settings.get('morning_time')} / {settings.get('fact_time')}\n"
        f"⏭ Следующий запуск: {scheduler.next_run_text(settings)}"
    )
    markup = keyboards.admin_menu(stats, cfg["model"], settings.get("autopilot") == "1")
    return text, markup


async def render_channels() -> tuple[str, InlineKeyboardMarkup]:
    channels = await db.list_channels()
    if not channels:
        body = "Пока ни одного канала. Добавьте канал, чтобы публиковать посты."
    else:
        lines = []
        for index, channel in enumerate(channels, start=1):
            name = f"@{channel['username']}" if channel["username"] else ""
            title = channel["title"] or name or channel["chat_id"]
            lines.append(
                f"{index}. <b>{html.escape(title)}</b>{(' · ' + html.escape(name)) if name else ''}\n"
                f"   утро {'✅' if channel['morning'] else '—'} · "
                f"факт {'✅' if channel['fact'] else '—'} · "
                f"свой пост {'✅' if channel['custom'] else '—'} · "
                f"{'включён' if channel['enabled'] else 'выключен'}"
            )
        body = "\n".join(lines)
    text = (
        "📢 <b>Каналы</b>\n\n"
        f"{body}\n\n"
        "Кнопки: <b>1 🌅</b> — утренние посты, <b>1 ☀️</b> — факты, "
        "<b>⏸</b> — вкл/выкл канал, <b>🗑</b> — удалить.\n"
        "Бот должен быть администратором канала с правом публикации."
    )
    return text, keyboards.channels_menu(channels)


async def render_admins(viewer_id: int) -> tuple[str, InlineKeyboardMarkup]:
    admins = await db.list_admins()
    lines = []
    for admin in admins:
        name = admin["full_name"] or admin["username"] or "без имени"
        role = "владелец" if admin["is_owner"] else "админ"
        lines.append(f"• <b>{html.escape(name)}</b> · <code>{admin['user_id']}</code> · {role}")
    can_manage = await access.is_owner(viewer_id)
    hint = ("Владельцы из .env защищены от удаления."
            if can_manage else "Управлять доступами может только владелец.")
    text = "👥 <b>Админы</b>\n\n" + ("\n".join(lines) or "Список пуст.") + f"\n\n{hint}"
    return text, keyboards.admins_menu(admins, can_manage)


async def render_llm() -> tuple[str, InlineKeyboardMarkup]:
    cfg = await llm.get_llm()
    text = (
        "🧠 <b>Нейросеть</b>\n\n"
        f"Провайдер: <b>{llm.provider_label(cfg['provider'])}</b>\n"
        f"Модель: <code>{html.escape(cfg['model'] or '—')}</code>\n"
        f"Base URL: <code>{html.escape(cfg['base_url'] or '—')}</code>\n"
        f"Ключ: <code>{html.escape(llm.mask_key(cfg['api_key']))}</code>\n"
        f"Лимит ответа: <b>{cfg['max_tokens']}</b> токенов\n\n"
        "Сменить провайдера, ключ или модель можно здесь. "
        "После смены нажмите «📡 Проверить связь»."
    )
    return text, keyboards.llm_menu()


async def render_templates() -> tuple[str, InlineKeyboardMarkup]:
    settings = await db.get_settings(["morning_template", "fact_template"])
    morning = html.escape(settings["morning_template"][:900])
    fact = html.escape(settings["fact_template"][:900])
    text = (
        "📝 <b>Шаблоны</b>\n\n"
        f"<b>🌅 Утренний</b>\n<pre>{morning}</pre>\n\n"
        f"<b>☀️ Дневной</b>\n<pre>{fact}</pre>\n\n"
        "Доступные подстановки: " + ", ".join(html.escape(key) for key in templates.PLACEHOLDERS)
    )
    return text, keyboards.templates_menu()


async def render_brand() -> tuple[str, InlineKeyboardMarkup]:
    settings = await db.get_settings([slug for slug, _ in BRAND_FIELDS])
    lines = []
    for slug, label in BRAND_FIELDS:
        value = (settings.get(slug) or "—").replace("\n", " ")
        lines.append(f"<b>{label}:</b> {html.escape(value[:160])}")
    text = "🎨 <b>Бренд и стиль</b>\n\n" + "\n".join(lines)
    return text, keyboards.brand_menu(BRAND_FIELDS)


async def render_schedule() -> tuple[str, InlineKeyboardMarkup]:
    settings = await db.get_settings(["autopilot", "morning_time", "fact_time"])
    auto = settings.get("autopilot") == "1"
    channels = await db.list_channels(enabled_only=True)
    vk_groups = await db.list_vk_groups(enabled_only=True)
    text = (
        "🕗 <b>Расписание</b>\n\n"
        f"Автопостинг: <b>{'включён' if auto else 'выключен'}</b>\n"
        f"🌅 Утренний пост: <b>{settings.get('morning_time')}</b>\n"
        f"☀️ Факт дня: <b>{settings.get('fact_time')}</b>\n"
        f"⏭ Следующий запуск: {scheduler.next_run_text(settings)}\n"
        f"📢 Каналов включено: {len(channels)} · 📘 Сообществ ВК: {len(vk_groups)}\n\n"
        "В заданное время бот сам пришлёт черновик — публикуете вы."
    )
    return text, keyboards.schedule_menu(auto)


async def render_vk() -> tuple[str, InlineKeyboardMarkup]:
    groups = await db.list_vk_groups()
    settings = await vk.get_settings()
    lines = []
    for index, group in enumerate(groups, start=1):
        name = vk.group_label(group)
        lines.append(
            f"{index}. <b>{html.escape(name)}</b> · id {group['group_id']}\n"
            f"   утро {'✅' if group['morning'] else '—'} · "
            f"факт {'✅' if group['fact'] else '—'} · "
            f"свой пост {'✅' if group['custom'] else '—'} · "
            f"{'включено' if group['enabled'] else 'выключено'}"
        )
    body = "\n".join(lines) or "Пока ни одного сообщества. Добавьте группу ВКонтакте."
    kind_note = ""
    if settings.get("kind") == "group":
        kind_note = (
            "\n⚠️ Это ключ сообщества: текст он публикует, но фото ВКонтакте "
            "не загружает. Для картинок нужен ключ пользователя-администратора "
            "с правами «Стена» и «Фотографии»."
        )
    text = (
        "📘 <b>ВКонтакте</b>\n\n"
        f"Токен: <code>{html.escape(vk.mask_token(settings['token']))}</code>\n"
        f"Тип ключа: <b>{html.escape(vk.token_kind_label(settings.get('kind', '')))}</b>\n"
        f"Версия API: <b>{html.escape(settings['version'])}</b>\n\n"
        f"{body}\n\n"
        "Посты уходят на стену сообщества от его имени. Для текста подойдёт ключ "
        "сообщества, но <b>для фото нужен ключ пользователя-администратора</b> "
        "с правами «Стена» и «Фотографии» — ключи сообществ фото не загружают."
        f"{kind_note}\n"
        "Кнопки: <b>1 🌅</b> — утренние, <b>☀️</b> — факты, <b>✍️</b> — свои посты, "
        "<b>⏸</b> — вкл/выкл, <b>🗑</b> — удалить."
    )
    return text, keyboards.vk_menu(groups, bool(settings["token"]))


async def render_kb() -> tuple[str, InlineKeyboardMarkup]:
    settings = await db.get_settings(["kb_enabled"])
    stats = await knowledge.stats()
    materials = await db.list_materials(limit=50)
    enabled = settings.get("kb_enabled") == "1"
    lines = []
    for material in materials[:12]:
        mark = "✅" if material["enabled"] else "⏸"
        lines.append(
            f"{mark} <b>#{material['id']}</b> · {html.escape(material['title'] or 'Материал')} "
            f"— {material['chars']} симв."
        )
    body = "\n".join(lines) or "Материалов пока нет."
    text = (
        "📚 <b>База знаний</b>\n\n"
        f"Материалов: <b>{stats['materials']}</b> · фрагментов: <b>{stats['chunks']}</b> · "
        f"символов: <b>{stats['chars']}</b>\n"
        f"Использование при генерации: <b>{'включено' if enabled else 'выключено'}</b>\n\n"
        f"{body}\n\n"
        "Загрузите текст или файл (.txt, .md, .csv, .json, .log, .docx) — бот разобьёт его "
        "на фрагменты и будет опираться на них при генерации постов и ответов.\n"
        "Кнопка «❓ Спросить» отвечает <b>только по материалам</b>."
    )
    return text, keyboards.kb_menu(materials, enabled)


async def render_stats() -> tuple[str, InlineKeyboardMarkup]:
    settings = await db.get_settings()
    stats = await db.stats()
    by = stats["by_status"]
    cfg = await llm.get_llm()
    last = stats["last_published"]
    last_text = f"#{last['id']} · {scheduler.format_local(last['published_at'])}" if last else "—"
    text = (
        "📊 <b>Статистика</b>\n\n"
        f"Черновики: <b>{by.get('draft', 0)}</b>\n"
        f"Запланировано: <b>{by.get('approved', 0)}</b>\n"
        f"Опубликовано: <b>{by.get('published', 0)}</b>\n"
        f"Ошибки: <b>{by.get('failed', 0) + by.get('unknown', 0)}</b>\n"
        f"Доставок (Telegram + ВК): <b>{stats['delivered']}</b>\n"
        f"Каналов включено: <b>{stats['channels']}</b> · "
        f"сообществ ВК: <b>{stats.get('vk_groups', 0)}</b>\n"
        f"Материалов в базе знаний: <b>{stats.get('materials', 0)}</b>\n"
        f"Последняя публикация: {last_text}\n"
        f"Следующий запуск: {scheduler.next_run_text(settings)}\n"
        f"ИИ: {llm.provider_label(cfg['provider'])} · {html.escape(cfg['model'])}"
    )
    return text, keyboards.back("adm:back")


SECTIONS = {
    "channels": render_channels,
    "vk": render_vk,
    "llm": render_llm,
    "templates": render_templates,
    "brand": render_brand,
    "kb": render_kb,
    "schedule": render_schedule,
    "stats": render_stats,
}


# --------------------------------- вход ------------------------------------
@router.message(Command("admin"))
@router.message(F.text == keyboards.BTN_ADMIN)
async def admin_entry(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    await state.clear()
    text, markup = await render_panel()
    await send(message, text, markup)


@router.message(F.text == keyboards.BTN_AUTO)
async def auto_entry(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    await state.clear()
    text, markup = await render_schedule()
    await send(message, text, markup)


@router.callback_query(F.data.startswith("adm:"))
async def admin_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    action = (callback.data or "").split(":", 1)[1]
    if action == "back":
        text, markup = await render_panel()
        await edit(callback, text, markup)
        await callback.answer()
    elif action == "close":
        try:
            await callback.message.edit_text("Админ-панель закрыта.")
        except Exception:
            pass
        await callback.answer()
    elif action == "auto":
        current = await db.get_setting("autopilot")
        await db.set_setting("autopilot", "0" if current == "1" else "1")
        text, markup = await render_panel()
        await edit(callback, text, markup)
        await callback.answer("Автопостинг переключён")
    elif action == "channels":
        text, markup = await render_channels()
        await edit(callback, text, markup)
        await callback.answer()
    elif action == "admins":
        text, markup = await render_admins(callback.from_user.id)
        await edit(callback, text, markup)
        await callback.answer()
    elif action == "add":
        if not await access.is_owner(callback.from_user.id):
            await callback.answer("Только владелец может добавлять админов", show_alert=True)
            return
        await state.set_state(AdminStates.admin_add)
        await callback.answer()
        await callback.message.answer(
            "👤 Пришлите числовой Telegram ID нового админа или перешлите его сообщение.\n"
            "Отмена — /cancel."
        )
    elif action.startswith("delok:"):
        if not await access.is_owner(callback.from_user.id):
            await callback.answer("Только владелец может удалять админов", show_alert=True)
            return
        user_id = int(action.split(":")[1])
        if user_id in config.admin_ids:
            await callback.answer("Владельца из .env удалить нельзя", show_alert=True)
            return
        if user_id == callback.from_user.id:
            await callback.answer("Нельзя удалить самого себя", show_alert=True)
            return
        removed = await db.remove_admin(user_id)
        text, markup = await render_admins(callback.from_user.id)
        await edit(callback, text, markup)
        await callback.answer("Удалён" if removed else "Не найден")
    elif action.startswith("del:"):
        if not await access.is_owner(callback.from_user.id):
            await callback.answer("Только владелец может удалять админов", show_alert=True)
            return
        user_id = int(action.split(":")[1])
        target = await db.get_admin(user_id)
        if not target:
            await callback.answer("Админ не найден", show_alert=True)
            return
        if user_id in config.admin_ids or target["is_owner"]:
            await callback.answer("Владельца удалить нельзя", show_alert=True)
            return
        name = target["full_name"] or target["username"] or str(user_id)
        await edit(callback, f"Удалить доступ для <b>{html.escape(name)}</b>?",
                   keyboards.admin_delete_confirm(target))
        await callback.answer()
    elif action in SECTIONS:
        text, markup = await SECTIONS[action]()
        await edit(callback, text, markup)
        await callback.answer()
    else:
        await callback.answer()


# -------------------------------- каналы -----------------------------------
async def find_channel(channel_id: int) -> dict | None:
    for channel in await db.list_channels():
        if channel["id"] == channel_id:
            return channel
    return None


@router.callback_query(F.data.startswith("ch:"))
async def channel_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    parts = (callback.data or "").split(":")
    action = parts[1]
    if action == "add":
        await state.set_state(AdminStates.channel_add)
        await callback.answer()
        await callback.message.answer(
            "📢 Пришлите @username канала, его ID вида <code>-100…</code> "
            "или перешлите любой пост из канала.\n\n"
            "Бот уже должен быть администратором канала с правом публикации.\n"
            "Отмена — /cancel."
        )
        return
    try:
        channel_id = int(parts[2])
    except (IndexError, ValueError):
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    channel = await find_channel(channel_id)
    if not channel:
        await callback.answer("Канал не найден", show_alert=True)
        return
    if action == "del":
        await edit(callback, f"Удалить канал <b>{html.escape(channel['title'] or channel['chat_id'])}</b> "
                             "из автопостинга?", keyboards.channel_delete_confirm(channel))
        await callback.answer()
        return
    if action == "delok":
        await db.remove_channel(channel_id)
        text, markup = await render_channels()
        await edit(callback, text, markup)
        await callback.answer("Канал удалён")
        return
    if action == "toggle":
        await db.update_channel(channel_id, enabled=0 if channel["enabled"] else 1)
        await callback.answer("Переключено")
    elif action in ("morning", "fact", "custom"):
        await db.update_channel(channel_id, **{action: 0 if channel[action] else 1})
        await callback.answer("Переключено")
    else:
        await callback.answer()
        return
    text, markup = await render_channels()
    await edit(callback, text, markup)


@router.message(AdminStates.channel_add)
async def channel_add_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    origin = message.forward_origin
    chat_ref: str | int | None = None
    title = ""
    username = ""
    if isinstance(origin, MessageOriginChannel):
        chat_ref = origin.chat.id
        title = origin.chat.title or ""
        username = origin.chat.username or ""
    elif message.text:
        raw = message.text.strip()
        if raw.startswith(("https://t.me/", "t.me/")):
            raw = "@" + raw.rstrip("/").split("/")[-1]
        chat_ref = raw
    if not chat_ref:
        await message.answer("Пришлите @username, ID канала или перешлите пост из канала.")
        return
    try:
        chat = await message.bot.get_chat(chat_ref)
    except Exception:
        await message.answer("Не нашёл канал. Проверьте @username или ID и что бот добавлен в канал.")
        return
    if chat.type != ChatType.CHANNEL:
        await message.answer("Это не канал. Добавить можно только Telegram-канал.")
        return
    try:
        me = await message.bot.get_me()
        member = await message.bot.get_chat_member(chat.id, me.id)
    except Exception:
        await message.answer("Не удалось проверить права бота в канале.")
        return
    if member.status not in ("administrator", "creator"):
        await message.answer("Бот не администратор этого канала. Добавьте бота админом "
                             "с правом публикации сообщений и попробуйте снова.")
        return
    if getattr(member, "can_post_messages", True) is False:
        await message.answer("У бота нет права публиковать сообщения в этом канале. "
                             "Включите «Публикация сообщений» в правах администратора.")
        return
    await db.add_channel(str(chat.id), chat.title or title, chat.username or username,
                         message.from_user.id)
    await state.clear()
    text, markup = await render_channels()
    await message.answer(f"✅ Канал <b>{html.escape(chat.title or str(chat.id))}</b> добавлен.")
    await message.answer(text, reply_markup=markup)


# ------------------------------ ВКонтакте ----------------------------------
async def save_vk_and_show(message: Message, answer: str) -> None:
    text, markup = await render_vk()
    await message.answer(answer)
    await message.answer(text, reply_markup=markup)


async def find_vk_group(group_id: int) -> dict | None:
    for group in await db.list_vk_groups():
        if group["group_id"] == group_id:
            return group
    return None


@router.callback_query(F.data.startswith("vk:"))
async def vk_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    parts = (callback.data or "").split(":")
    action = parts[1]
    if action == "token":
        await state.set_state(AdminStates.vk_token)
        cfg = await vk.get_settings()
        await callback.answer()
        await callback.message.answer(
            "🔑 <b>Ключ доступа ВКонтакте</b>\n\n"
            f"Сейчас: <code>{html.escape(vk.mask_token(cfg['token']))}</code>\n"
            f"Тип: <b>{html.escape(vk.token_kind_label(cfg.get('kind', '')))}</b>\n\n"
            "Пришлите ключ одним сообщением. Он сохранится в базе и будет показан маскированно.\n\n"
            "<b>Для постов с фото</b> нужен ключ <b>пользователя-администратора</b> "
            "с правами «Стена» и «Фотографии» (создаётся в приложении на dev.vk.com). "
            "Ключ сообщества подходит только для текста — фото с ним ВКонтакте "
            "загружать не даёт.\n"
            "Отмена — /cancel."
        )
        return
    if action == "add":
        cfg = await vk.get_settings()
        if not cfg["token"]:
            await callback.answer("Сначала задайте токен ВКонтакте", show_alert=True)
            return
        await state.set_state(AdminStates.vk_add)
        await callback.answer()
        await callback.message.answer(
            "📘 Пришлите ссылку на сообщество или его ID:\n"
            "<code>https://vk.com/club123</code>, <code>club123</code>, <code>-123</code>.\n\n"
            "Вы должны быть администратором сообщества, а у токена — права на стену и фото.\n"
            "Отмена — /cancel."
        )
        return
    if action == "test":
        await callback.answer("Проверяю связь…")
        ok, result = await vk.test_connection()
        await callback.message.answer(result)
        return
    try:
        group_id = int(parts[2])
    except (IndexError, ValueError):
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    group = await find_vk_group(group_id)
    if not group:
        await callback.answer("Сообщество не найдено", show_alert=True)
        return
    if action == "del":
        await edit(callback,
                   f"Удалить сообщество <b>{html.escape(vk.group_label(group))}</b> "
                   "из автопостинга?", keyboards.vk_delete_confirm(group))
        await callback.answer()
        return
    if action == "delok":
        await db.remove_vk_group(group_id)
        text, markup = await render_vk()
        await edit(callback, text, markup)
        await callback.answer("Сообщество удалено")
        return
    if action == "toggle":
        await db.update_vk_group(group_id, enabled=0 if group["enabled"] else 1)
        await callback.answer("Переключено")
    elif action in ("morning", "fact", "custom"):
        await db.update_vk_group(group_id, **{action: 0 if group[action] else 1})
        await callback.answer("Переключено")
    else:
        await callback.answer()
        return
    text, markup = await render_vk()
    await edit(callback, text, markup)


@router.message(AdminStates.vk_token)
async def vk_token_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    token = (message.text or "").strip()
    if not 10 <= len(token) <= 500:
        await message.answer("Ключ выглядит некорректно (10–500 символов).")
        return
    await db.set_setting("vk_token", token)
    try:
        await message.delete()
    except Exception:
        pass
    progress = await message.answer("⏳ Проверяю ключ ВКонтакте…")
    kind = await vk.detect_token_type(token)
    await db.set_setting("vk_token_kind", kind)
    await state.clear()
    try:
        await progress.delete()
    except Exception:
        pass
    note = ""
    if kind == "group":
        note = ("\n⚠️ Это ключ сообщества: текст публикуется, но <b>фото ВКонтакте "
                "не загружает</b>. Для картинок нужен ключ пользователя-администратора "
                "с правами «Стена» и «Фотографии».")
    elif kind == "user":
        note = "\n✅ Ключ пользователя: фото тоже будут загружаться."
    elif kind == "unknown":
        note = ("\n❔ Не удалось определить тип ключа. Если фото не публикуются — "
                "проверьте, что это ключ пользователя-администратора с правами "
                "«Стена» и «Фотографии».")
    await save_vk_and_show(
        message,
        f"✅ Токен ВКонтакте сохранён: <code>{html.escape(vk.mask_token(token))}</code>\n"
        f"Тип ключа: <b>{html.escape(vk.token_kind_label(kind))}</b>.{note}\n"
        "Если сообщение с ключом осталось — удалите его вручную.",
    )


@router.message(AdminStates.vk_add)
async def vk_add_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    ref = (message.text or "").strip()
    if not ref:
        await message.answer("Пришлите ссылку на сообщество или его ID.")
        return
    progress = await message.answer("⏳ Проверяю сообщество…")
    try:
        info = await vk.resolve_group(ref)
    except Exception as exc:  # noqa: BLE001 — показываем причину администратору
        await progress.edit_text(f"⚠️ {html.escape(str(exc)[:300])}")
        return
    await db.add_vk_group(info["group_id"], info["name"], "", message.from_user.id)
    await state.clear()
    try:
        await progress.delete()
    except Exception:
        pass
    text, markup = await render_vk()
    note = ""
    if not info.get("is_admin"):
        note = ("\n\n⚠️ ВКонтакте не подтвердил права администратора. Если публикация "
                "не пройдёт, проверьте роль и права ключа.")
    await message.answer(
        f"✅ Сообщество <b>{html.escape(info['name'])}</b> · id {info['group_id']} добавлено.{note}"
    )
    await message.answer(text, reply_markup=markup)


# ------------------------------ база знаний --------------------------------
async def save_kb_and_show(message: Message, answer: str) -> None:
    text, markup = await render_kb()
    await message.answer(answer)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("kb:"))
async def kb_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    parts = (callback.data or "").split(":")
    action = parts[1]
    if action == "add":
        await state.set_state(AdminStates.kb_add)
        await callback.answer()
        await callback.message.answer(
            "📚 <b>Новый материал</b>\n\n"
            "Пришлите текст сообщением или файл: .txt, .md, .csv, .json, .log, .docx "
            "(до 2 МБ).\n"
            "Бот разобьёт материал на фрагменты и будет опираться на них в ответах.\n"
            "Отмена — /cancel."
        )
        return
    if action == "ask":
        if not (await db.list_materials(limit=1)):
            await callback.answer("Сначала загрузите материалы", show_alert=True)
            return
        await state.set_state(AdminStates.kb_ask)
        await callback.answer()
        await callback.message.answer(
            "❓ <b>Вопрос по материалам</b>\n\n"
            "Напишите вопрос — модель ответит только по загруженным материалам. "
            "Если ответа в них нет, так и скажет.\n"
            "Отмена — /cancel."
        )
        return
    if action == "toggle":
        current = await db.get_setting("kb_enabled")
        await db.set_setting("kb_enabled", "0" if current == "1" else "1")
        text, markup = await render_kb()
        await edit(callback, text, markup)
        await callback.answer("Переключено")
        return
    if action == "clear":
        await edit(callback, "Удалить <b>все</b> материалы базы знаний?",
                   keyboards.kb_clear_confirm())
        await callback.answer()
        return
    if action == "clearok":
        await db.clear_materials()
        text, markup = await render_kb()
        await edit(callback, text, markup)
        await callback.answer("Все материалы удалены")
        return
    try:
        material_id = int(parts[2])
    except (IndexError, ValueError):
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    material = await db.get_material(material_id)
    if not material:
        await callback.answer("Материал не найден", show_alert=True)
        return
    if action == "del":
        await edit(callback,
                   f"Удалить материал <b>#{material['id']} · "
                   f"{html.escape(material['title'] or 'Материал')}</b>?",
                   keyboards.kb_delete_confirm(material))
        await callback.answer()
        return
    if action == "delok":
        await db.remove_material(material_id)
        text, markup = await render_kb()
        await edit(callback, text, markup)
        await callback.answer("Материал удалён")
        return
    await callback.answer()


@router.message(AdminStates.kb_add)
async def kb_add_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    if message.document:
        document = message.document
        if document.file_size and document.file_size > knowledge.MAX_FILE_BYTES:
            await message.answer("Файл больше 2 МБ — загрузите материал частями.")
            return
        name = document.file_name or "материал"
        extension = Path(name).suffix.lower()
        if extension not in knowledge.ALLOWED_EXTENSIONS:
            await message.answer(
                "Поддерживаются .txt, .md, .csv, .json, .log и .docx. "
                "Пришлите файл в одном из этих форматов."
            )
            return
        buffer = BytesIO()
        try:
            await message.bot.download(document, destination=buffer)
        except Exception:
            await message.answer("Не удалось скачать файл из Telegram. Попробуйте ещё раз.")
            return
        try:
            title, text = knowledge.extract_document(name, buffer.getvalue())
        except knowledge.MaterialError as exc:
            await message.answer(f"⚠️ {exc}")
            return
        source = name
    elif message.text:
        text = message.text.strip()
        if len(text) < 20:
            await message.answer("Слишком короткий материал — нужно хотя бы 20 символов.")
            return
        title = knowledge.title_from_text(text)
        source = f"Telegram · {message.from_user.id}"
    else:
        await message.answer("Пришлите текст или файл с материалом.")
        return

    try:
        material_id, chunks = await knowledge.add_material(
            title=title, text=text, source=source, added_by=message.from_user.id
        )
    except knowledge.MaterialError as exc:
        await message.answer(f"⚠️ {exc}")
        return
    await state.clear()
    await save_kb_and_show(
        message,
        f"✅ Материал <b>#{material_id}</b> добавлен: "
        f"{html.escape(title[:80])} · фрагментов: <b>{chunks}</b>.",
    )


@router.message(AdminStates.kb_ask)
async def kb_ask_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    question = (message.text or "").strip()
    if len(question) < 3:
        await message.answer("Напишите вопрос хотя бы из трёх символов.")
        return
    await state.clear()
    progress = await message.answer("⏳ Ищу ответ в материалах…")
    try:
        result = await generation.answer_from_knowledge(question)
    except Exception as exc:  # noqa: BLE001 — показываем причину администратору
        await progress.edit_text(f"⚠️ Не удалось ответить: {html.escape(str(exc)[:250])}")
        return
    try:
        await progress.delete()
    except Exception:
        pass
    lines = [f"❓ <b>Вопрос:</b> {html.escape(question)}",
             f"💬 {html.escape(result['answer'])}"]
    if result.get("sources"):
        sources = " · ".join(
            html.escape(f"{item['title']}" + (f" ({item['source']})" if item["source"] else ""))
            for item in result["sources"]
        )
        lines.append(f"📚 <b>Источники:</b> {sources}")
    await message.answer("\n\n".join(lines),
                         reply_markup=keyboards.back("adm:kb", "⬅️ К материалам"))


# -------------------------------- админы -----------------------------------
@router.message(AdminStates.admin_add)
async def admin_add_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    if not await access.is_owner(message.from_user.id):
        await state.clear()
        await message.answer("Добавлять админов может только владелец.")
        return
    user_id: int | None = None
    username = ""
    full_name = ""
    origin = message.forward_origin
    if isinstance(origin, MessageOriginUser):
        user = origin.sender_user
        user_id, username, full_name = user.id, user.username or "", user.full_name
        if user.is_bot:
            await message.answer("Это бот, а не человек.")
            return
    elif message.text and message.text.strip().lstrip("-").isdigit():
        user_id = int(message.text.strip())
    if not user_id:
        await message.answer("Нужен числовой ID или пересланное сообщение от пользователя.")
        return
    await db.add_admin(user_id, username=username, full_name=full_name,
                       added_by=message.from_user.id)
    await state.clear()
    note = ""
    try:
        await message.bot.send_message(
            user_id,
            "✅ Вам выдан доступ к боту кофейни 1638. Нажмите /start, чтобы открыть меню.",
        )
    except Exception:
        note = "\nПользователь ещё не нажимал /start — попросите его открыть бота."
    text, markup = await render_admins(message.from_user.id)
    await message.answer(f"✅ Админ <code>{user_id}</code> добавлен.{note}")
    await message.answer(text, reply_markup=markup)


# ------------------------------- нейросеть ---------------------------------
async def save_llm_and_show(message: Message, answer: str) -> None:
    text, markup = await render_llm()
    await message.answer(answer)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("llm:"))
async def llm_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    action = (callback.data or "").split(":")[1]
    if action == "provider":
        cfg = await llm.get_llm()
        await edit(callback, "🤖 <b>Провайдер</b>\n\nВыберите провайдера. "
                             "После смены проверьте ключ и модель.",
                   keyboards.providers_menu(cfg["provider"]))
        await callback.answer()
    elif action == "set":
        key = (callback.data or "").split(":")[2]
        preset = llm.PROVIDERS.get(key)
        if not preset:
            await callback.answer("Неизвестный провайдер", show_alert=True)
            return
        await db.set_setting("llm_provider", key)
        if preset["base_url"]:
            await db.set_setting("llm_base_url", preset["base_url"])
        if preset["model"]:
            await db.set_setting("llm_model", preset["model"])
        text, markup = await render_llm()
        await edit(callback, text, markup)
        note = "Провайдер изменён."
        if preset["needs_key"]:
            cfg = await llm.get_llm()
            if not cfg["api_key"]:
                note += " Не забудьте указать API-ключ."
        await callback.answer(note, show_alert=True)
    elif action == "model":
        await state.set_state(AdminStates.llm_model)
        cfg = await llm.get_llm()
        await callback.answer()
        await callback.message.answer(
            f"🧩 Текущая модель: <code>{html.escape(cfg['model'] or '—')}</code>\n"
            "Пришлите новую модель, например <code>deepseek-chat</code> или <code>gpt-4o-mini</code>."
        )
    elif action == "base":
        await state.set_state(AdminStates.llm_base)
        cfg = await llm.get_llm()
        await callback.answer()
        await callback.message.answer(
            f"🌐 Текущий Base URL: <code>{html.escape(cfg['base_url'] or '—')}</code>\n"
            "Пришлите новый URL, например <code>https://api.deepseek.com</code>."
        )
    elif action == "key":
        await state.set_state(AdminStates.llm_key)
        await callback.answer()
        await callback.message.answer(
            "🔑 Пришлите API-ключ одним сообщением.\n"
            "Я сохраню его и не буду показывать целиком. Сообщение с ключом попробую удалить."
        )
    elif action == "tokens":
        await state.set_state(AdminStates.llm_tokens)
        cfg = await llm.get_llm()
        await callback.answer()
        await callback.message.answer(
            f"🔢 Текущий лимит: <b>{cfg['max_tokens']}</b> токенов.\n"
            "Пришлите число от 50 до 2000. Для коротких постов хватает 300–500."
        )
    elif action == "test":
        await callback.answer("Проверяю связь…")
        ok, result = await llm.test_connection()
        await callback.message.answer(result)
    else:
        await callback.answer()


@router.message(AdminStates.llm_model)
async def llm_model_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    model = (message.text or "").strip()
    if not 1 <= len(model) <= 120:
        await message.answer("Модель — от 1 до 120 символов.")
        return
    await db.set_setting("llm_model", model)
    await state.clear()
    await save_llm_and_show(message, f"✅ Модель: <code>{html.escape(model)}</code>")


@router.message(AdminStates.llm_base)
async def llm_base_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    url = llm.normalize_base(message.text or "")
    if not url.startswith(("http://", "https://")):
        await message.answer("URL должен начинаться с http:// или https://.")
        return
    await db.set_setting("llm_base_url", url)
    await state.clear()
    await save_llm_and_show(message, f"✅ Base URL: <code>{html.escape(url)}</code>")


@router.message(AdminStates.llm_key)
async def llm_key_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    key = (message.text or "").strip()
    if not 8 <= len(key) <= 300:
        await message.answer("Ключ выглядит некорректно (8–300 символов).")
        return
    await db.set_setting("llm_api_key", key)
    try:
        await message.delete()
    except Exception:
        pass
    await state.clear()
    await save_llm_and_show(message, f"✅ Ключ сохранён: <code>{html.escape(llm.mask_key(key))}</code>\n"
                                   "Если сообщение с ключом осталось — удалите его вручную.")


@router.message(AdminStates.llm_tokens)
async def llm_tokens_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    try:
        value = int((message.text or "").strip())
    except ValueError:
        await message.answer("Нужно число от 50 до 2000.")
        return
    if not 50 <= value <= 2000:
        await message.answer("Нужно число от 50 до 2000.")
        return
    await db.set_setting("llm_max_tokens", str(value))
    await state.clear()
    await save_llm_and_show(message, f"✅ Лимит ответа: <b>{value}</b> токенов")


# -------------------------------- шаблоны ----------------------------------
@router.callback_query(F.data.startswith("tpl:"))
async def template_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    parts = (callback.data or "").split(":")
    action = parts[1]
    if action == "edit":
        kind = parts[2]
        await state.set_state(AdminStates.template_edit)
        await state.update_data(kind=kind)
        current = await db.get_setting(f"{kind}_template")
        label = "утреннего" if kind == "morning" else "дневного"
        await callback.answer()
        await callback.message.answer(
            f"📝 Новый шаблон {label} поста.\n\n"
            f"<b>Сейчас:</b>\n<pre>{html.escape(current[:1500])}</pre>\n"
            "Пришлите новый текст (10–3000 символов).\n"
            f"Подстановки: {', '.join(html.escape(k) for k in templates.PLACEHOLDERS)}\n"
            "Отмена — /cancel."
        )
    elif action == "reset":
        await db.set_setting("morning_template", templates.DEFAULT_MORNING_TEMPLATE)
        await db.set_setting("fact_template", templates.DEFAULT_FACT_TEMPLATE)
        text, markup = await render_templates()
        await edit(callback, text, markup)
        await callback.answer("Шаблоны сброшены")
    else:
        await callback.answer()


@router.message(AdminStates.template_edit)
async def template_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    data = await state.get_data()
    kind = data.get("kind", "morning")
    value = (message.text or "").strip()
    if not 10 <= len(value) <= 3000:
        await message.answer("Шаблон — от 10 до 3000 символов.")
        return
    await db.set_setting(f"{kind}_template", value)
    await state.clear()
    text, markup = await render_templates()
    await message.answer("✅ Шаблон обновлён.")
    await message.answer(text, reply_markup=markup)


# --------------------------------- бренд -----------------------------------
@router.callback_query(F.data.startswith("brand:"))
async def brand_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    slug = (callback.data or "").split(":", 1)[1]
    if slug not in {key for key, _ in BRAND_FIELDS}:
        await callback.answer("Неизвестное поле", show_alert=True)
        return
    label = dict(BRAND_FIELDS)[slug]
    current = await db.get_setting(slug)
    await state.set_state(AdminStates.brand_value)
    await state.update_data(slug=slug)
    limits = {"brand_name": 60, "brand_tone": 300, "brand_facts": 500,
              "default_cta": 200, "hashtags": 200, "signature": 300}
    await callback.answer()
    await callback.message.answer(
        f"{label}\n\n<b>Сейчас:</b>\n<pre>{html.escape(current[:1200] or '—')}</pre>\n"
        f"Пришлите новое значение (до {limits[slug]} символов).\n"
        "Отмена — /cancel."
    )


@router.message(AdminStates.brand_value)
async def brand_value_received(message: Message, state: FSMContext) -> None:
    if not await guard_message(message):
        return
    data = await state.get_data()
    slug = data.get("slug", "")
    if slug not in {key for key, _ in BRAND_FIELDS}:
        await state.clear()
        return
    limits = {"brand_name": 60, "brand_tone": 300, "brand_facts": 500,
              "default_cta": 200, "hashtags": 200, "signature": 300}
    value = (message.text or "").strip()
    if len(value) > limits[slug]:
        await message.answer(f"Слишком длинно — до {limits[slug]} символов.")
        return
    if slug == "brand_name" and not value:
        await message.answer("Название не может быть пустым.")
        return
    await db.set_setting(slug, value)
    await state.clear()
    text, markup = await render_brand()
    await message.answer("✅ Сохранено.")
    await message.answer(text, reply_markup=markup)


# ------------------------------- расписание --------------------------------
@router.callback_query(F.data.startswith("sch:"))
async def schedule_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    parts = (callback.data or "").split(":")
    action = parts[1]
    if action == "auto":
        current = await db.get_setting("autopilot")
        await db.set_setting("autopilot", "0" if current == "1" else "1")
        text, markup = await render_schedule()
        await edit(callback, text, markup)
        await callback.answer("Переключено")
    elif action in ("morning", "fact"):
        await state.set_state(AdminStates.morning_time if action == "morning" else AdminStates.fact_time)
        await callback.answer()
        await callback.message.answer(
            "🕗 Пришлите время в формате <code>ЧЧ:ММ</code> (МСК) или выберите кнопкой.",
            reply_markup=keyboards.time_presets(action),
        )
    elif action == "gen":
        kind = parts[2]
        await callback.answer("Генерирую…")
        try:
            post, result = await scheduler.generate_draft(kind)
        except Exception as exc:
            await callback.message.answer(f"⚠️ Не удалось: {str(exc)[:200]}")
            return
        note = ""
        if not result.get("ai_ok"):
            note = ("⚠️ Нейросеть не ответила: " + (result.get("error") or "")[:160] +
                    "\nОтправлен резервный текст.")
        await scheduler.send_drafts(callback.bot, post, note=note)
    else:
        await callback.answer()


@router.callback_query(F.data.startswith("time:"))
async def time_preset_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await guard(callback):
        return
    parts = (callback.data or "").split(":")
    kind, value = parts[1], ":".join(parts[2:])
    hhmm = scheduler.parse_hhmm(value)
    if not hhmm:
        await callback.answer("Некорректное время", show_alert=True)
        return
    await db.set_setting(f"{kind}_time", f"{hhmm[0]:02d}:{hhmm[1]:02d}")
    await state.clear()
    text, markup = await render_schedule()
    await edit(callback, text, markup)
    await callback.answer("Сохранено")


async def save_time(message: Message, state: FSMContext, kind: str) -> None:
    if not await guard_message(message):
        return
    hhmm = scheduler.parse_hhmm(message.text or "")
    if not hhmm:
        await message.answer("Не понял время. Пример: <code>09:30</code>.")
        return
    value = f"{hhmm[0]:02d}:{hhmm[1]:02d}"
    await db.set_setting(f"{kind}_time", value)
    await state.clear()
    text, markup = await render_schedule()
    await message.answer(f"✅ Сохранено: <b>{value}</b> (МСК).")
    await message.answer(text, reply_markup=markup)


@router.message(AdminStates.morning_time)
async def morning_time_received(message: Message, state: FSMContext) -> None:
    await save_time(message, state, "morning")


@router.message(AdminStates.fact_time)
async def fact_time_received(message: Message, state: FSMContext) -> None:
    await save_time(message, state, "fact")
