"""Клавиатуры и токены защиты кнопок от устаревших действий."""
from __future__ import annotations

import hashlib

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from .config import config

BTN_NEW = "✍️ Создать пост"
BTN_QUEUE = "📋 Мои посты"
BTN_AUTO = "🕗 Автопостинг"
BTN_ADMIN = "🛠 Админ-панель"
BTN_SUPPORT = "🆘 Поддержка"
BTN_HELP = "❓ Помощь"

POST_ACTIONS = {"pub", "schn", "edit", "rewrite", "regen", "addphoto", "del"}
KIND_LABELS = {"morning": "🌅 Утренний", "fact": "☀️ Факт дня", "custom": "✍️ Свой пост"}


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_NEW)],
            [KeyboardButton(text=BTN_QUEUE), KeyboardButton(text=BTN_AUTO)],
            [KeyboardButton(text=BTN_ADMIN)],
            [KeyboardButton(text=BTN_SUPPORT), KeyboardButton(text=BTN_HELP)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выберите действие",
    )


def support_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="💬 Написать в поддержку", url=config.support_url)
    ]])


def new_post_kinds() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌅 Утренний пост", callback_data="new:morning")],
        [InlineKeyboardButton(text="☀️ Факт", callback_data="new:fact")],
        [InlineKeyboardButton(text="✏️ Свой вариант", callback_data="new:custom")],
    ])


def review_token(post: dict, signature: str = "") -> str:
    raw = f"{post['id']}|{post.get('text') or ''}|{post.get('image_path') or ''}|{signature}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:10]


def reviewed_actions(markup: InlineKeyboardMarkup | None, post: dict, signature: str) -> InlineKeyboardMarkup | None:
    """Добавляет к action-кнопкам токен, чтобы старые кнопки не срабатывали."""
    if markup is None:
        return None
    token = review_token(post, signature)
    for row in markup.inline_keyboard:
        for button in row:
            data = button.callback_data or ""
            if data and data.split(":")[0] in POST_ACTIONS and data.count(":") == 1:
                button.callback_data = f"{data}:{token}"
    return markup


def post_actions(post: dict, token: str | None = None, *, with_schedule: bool = True) -> InlineKeyboardMarkup:
    token = token or review_token(post)
    pid = post["id"]
    has_photo = bool(post.get("image_path"))
    photo_text = "📷 Заменить фото" if has_photo else "📷 Добавить фото"
    rows = [
        [
            InlineKeyboardButton(text="✅ Опубликовать", callback_data=f"pub:{pid}:{token}"),
            InlineKeyboardButton(text="🕒 Отложить", callback_data=f"schn:{pid}:{token}"),
        ],
        [
            InlineKeyboardButton(text=photo_text, callback_data=f"addphoto:{pid}:{token}"),
            InlineKeyboardButton(text="✏️ Изменить текст", callback_data=f"edit:{pid}:{token}"),
        ],
        [
            InlineKeyboardButton(text="🪄 ИИ-правка", callback_data=f"rewrite:{pid}:{token}"),
            InlineKeyboardButton(text="🔄 Другой вариант", callback_data=f"regen:{pid}:{token}"),
        ],
        [InlineKeyboardButton(text="🗑 Удалить", callback_data=f"del:{pid}:{token}")],
    ]
    if not with_schedule:
        rows = [row for row in rows if not any(b.callback_data.startswith("schn:") for b in row)]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def schedule_presets(post: dict, token: str) -> InlineKeyboardMarkup:
    pid = post["id"]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏰ Через час", callback_data=f"schn:{pid}:1h:{token}")],
        [InlineKeyboardButton(text="🌇 Сегодня 18:00", callback_data=f"schn:{pid}:today:{token}")],
        [InlineKeyboardButton(text="🌅 Завтра 09:00", callback_data=f"schn:{pid}:tomorrow:{token}")],
        [InlineKeyboardButton(text="🗓 Своё время", callback_data=f"schn:{pid}:custom:{token}")],
        [InlineKeyboardButton(text="✖️ Отмена", callback_data=f"view:{pid}")],
    ])


def time_presets(kind: str) -> InlineKeyboardMarkup:
    values = ("08:00", "09:00", "10:00", "12:00", "14:00", "16:00", "18:00")
    rows = [[InlineKeyboardButton(text=value, callback_data=f"time:{kind}:{value}")
             for value in values[i:i + 4]] for i in range(0, len(values), 4)]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:schedule")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_menu(stats: dict, llm_line: str, auto_on: bool) -> InlineKeyboardMarkup:
    vk_count = stats.get("vk_groups", 0)
    materials = stats.get("materials", 0)
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"📢 Каналы ({stats['channels']})", callback_data="adm:channels"),
            InlineKeyboardButton(text=f"📘 ВКонтакте ({vk_count})", callback_data="adm:vk"),
        ],
        [
            InlineKeyboardButton(text=f"👥 Админы ({stats['admins']})", callback_data="adm:admins"),
            InlineKeyboardButton(text="🧠 Нейросеть", callback_data="adm:llm"),
        ],
        [
            InlineKeyboardButton(text="📝 Шаблоны", callback_data="adm:templates"),
            InlineKeyboardButton(text="🎨 Бренд и стиль", callback_data="adm:brand"),
        ],
        [
            InlineKeyboardButton(text=f"📚 База знаний ({materials})", callback_data="adm:kb"),
            InlineKeyboardButton(text="🕗 Расписание", callback_data="adm:schedule"),
        ],
        [
            InlineKeyboardButton(text=f"📊 Статистика", callback_data="adm:stats"),
            InlineKeyboardButton(text=("⏸ Автопостинг вкл" if auto_on else "▶️ Автопостинг выкл"),
                                 callback_data="adm:auto"),
        ],
        [InlineKeyboardButton(text="✖️ Закрыть", callback_data="adm:close")],
    ])


def back(callback: str = "adm:back", text: str = "⬅️ Назад") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, callback_data=callback)]])


def channels_menu(channels: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index, channel in enumerate(channels, start=1):
        cid = channel["id"]
        rows.append([
            InlineKeyboardButton(
                text=f"{index} 🌅 {'✅' if channel['morning'] else '—'}",
                callback_data=f"ch:morning:{cid}",
            ),
            InlineKeyboardButton(
                text=f"{index} ☀️ {'✅' if channel['fact'] else '—'}",
                callback_data=f"ch:fact:{cid}",
            ),
            InlineKeyboardButton(
                text=f"{index} {'⏸' if channel['enabled'] else '▶️'}",
                callback_data=f"ch:toggle:{cid}",
            ),
            InlineKeyboardButton(text=f"{index} 🗑", callback_data=f"ch:del:{cid}"),
        ])
    rows.append([InlineKeyboardButton(text="➕ Добавить канал", callback_data="ch:add")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def channel_delete_confirm(channel: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить", callback_data=f"ch:delok:{channel['id']}"),
        InlineKeyboardButton(text="Отмена", callback_data="adm:channels"),
    ]])


def admins_menu(admins: list[dict], can_manage: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if can_manage:
        for admin in admins:
            if admin["is_owner"]:
                continue
            label = admin["full_name"] or admin["username"] or str(admin["user_id"])
            rows.append([InlineKeyboardButton(
                text=f"❌ {label[:22]} · {admin['user_id']}",
                callback_data=f"adm:del:{admin['user_id']}",
            )])
        rows.append([InlineKeyboardButton(text="➕ Добавить админа", callback_data="adm:add")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_delete_confirm(admin: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❌ Удалить доступ", callback_data=f"adm:delok:{admin['user_id']}"),
        InlineKeyboardButton(text="Отмена", callback_data="adm:admins"),
    ]])


def llm_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🤖 Провайдер", callback_data="llm:provider"),
            InlineKeyboardButton(text="🧩 Модель", callback_data="llm:model"),
        ],
        [
            InlineKeyboardButton(text="🔑 API-ключ", callback_data="llm:key"),
            InlineKeyboardButton(text="🌐 Base URL", callback_data="llm:base"),
        ],
        [InlineKeyboardButton(text="🔢 Лимит ответа", callback_data="llm:tokens")],
        [InlineKeyboardButton(text="📡 Проверить связь", callback_data="llm:test")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:back")],
    ])


def providers_menu(current: str) -> InlineKeyboardMarkup:
    from .llm import PROVIDERS

    rows = []
    items = list(PROVIDERS.items())
    for index in range(0, len(items), 2):
        row = []
        for key, preset in items[index:index + 2]:
            mark = "✅ " if key == current else ""
            row.append(InlineKeyboardButton(text=mark + preset["label"], callback_data=f"llm:set:{key}"))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:llm")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def templates_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🌅 Утренний", callback_data="tpl:edit:morning"),
            InlineKeyboardButton(text="☀️ Дневной", callback_data="tpl:edit:fact"),
        ],
        [InlineKeyboardButton(text="↩️ Сбросить оба шаблона", callback_data="tpl:reset")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:back")],
    ])


def brand_menu(fields: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    rows = []
    items = [(slug, label) for slug, label in fields]
    for index in range(0, len(items), 2):
        row = [InlineKeyboardButton(text=label, callback_data=f"brand:{slug}")
               for slug, label in items[index:index + 2]]
        rows.append(row)
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def schedule_menu(auto_on: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🌅 Время утра", callback_data="sch:morning"),
            InlineKeyboardButton(text="☀️ Время факта", callback_data="sch:fact"),
        ],
        [InlineKeyboardButton(text=("⏸ Выключить автопостинг" if auto_on else "▶️ Включить автопостинг"),
                              callback_data="sch:auto")],
        [
            InlineKeyboardButton(text="🚀 Утренний сейчас", callback_data="sch:gen:morning"),
            InlineKeyboardButton(text="🚀 Факт сейчас", callback_data="sch:gen:fact"),
        ],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:back")],
    ])


def vk_menu(groups: list[dict], token_set: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index, group in enumerate(groups, start=1):
        gid = group["group_id"]
        rows.append([
            InlineKeyboardButton(text=f"{index} 🌅{'✅' if group['morning'] else '—'}",
                                 callback_data=f"vk:morning:{gid}"),
            InlineKeyboardButton(text=f"☀️{'✅' if group['fact'] else '—'}",
                                 callback_data=f"vk:fact:{gid}"),
            InlineKeyboardButton(text=f"✍️{'✅' if group['custom'] else '—'}",
                                 callback_data=f"vk:custom:{gid}"),
            InlineKeyboardButton(text=("⏸" if group["enabled"] else "▶️"),
                                 callback_data=f"vk:toggle:{gid}"),
            InlineKeyboardButton(text="🗑", callback_data=f"vk:del:{gid}"),
        ])
    rows.append([
        InlineKeyboardButton(text=("🔑 Токен ✅" if token_set else "🔑 Задать токен"),
                             callback_data="vk:token"),
        InlineKeyboardButton(text="➕ Добавить", callback_data="vk:add"),
    ])
    rows.append([InlineKeyboardButton(text="📡 Проверить связь", callback_data="vk:test")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def vk_delete_confirm(group: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить", callback_data=f"vk:delok:{group['group_id']}"),
        InlineKeyboardButton(text="Отмена", callback_data="adm:vk"),
    ]])


def kb_menu(materials: list[dict], enabled: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text="➕ Загрузить материал", callback_data="kb:add"),
            InlineKeyboardButton(text="❓ Спросить", callback_data="kb:ask"),
        ],
        [InlineKeyboardButton(
            text=("⚙️ Материалы в генерации: вкл" if enabled else "⚙️ Материалы в генерации: выкл"),
            callback_data="kb:toggle",
        )],
    ]
    for material in materials[:8]:
        title = (material["title"] or "Материал").replace("\n", " ")[:24]
        mark = "✅" if material["enabled"] else "⏸"
        rows.append([InlineKeyboardButton(
            text=f"{mark} #{material['id']} · {title}",
            callback_data=f"kb:del:{material['id']}",
        )])
    if materials:
        rows.append([InlineKeyboardButton(text="🗑 Очистить всё", callback_data="kb:clear")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_delete_confirm(material: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить", callback_data=f"kb:delok:{material['id']}"),
        InlineKeyboardButton(text="Отмена", callback_data="adm:kb"),
    ]])


def kb_clear_confirm() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить все материалы", callback_data="kb:clearok"),
        InlineKeyboardButton(text="Отмена", callback_data="adm:kb"),
    ]])
