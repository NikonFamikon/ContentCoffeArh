"""Старт, меню, поддержка, помощь и статус."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from .. import access, db, keyboards, llm, scheduler
from ..config import config

router = Router(name="common")

DENIED = (
    "⛔️ Доступ запрещён.\n\n"
    "Это внутренний бот кофейни 1638. Если вам нужен доступ, напишите владельцу."
)


def greeting(name: str, settings: dict[str, str]) -> str:
    return (
        f"👋 Привет, {name}!\n\n"
        "Я бот кофейни 1638: готовлю посты, вы проверяете и публикуете.\n\n"
        f"Каждый день в <b>{settings.get('morning_time', '09:00')}</b> и "
        f"<b>{settings.get('fact_time', '14:00')}</b> пришлю два черновика:\n"
        "🌅 утреннее пожелание\n"
        "☀️ факт о напитках\n\n"
        "<b>Как это работает</b>\n"
        "1. Получаете черновик в этом чате.\n"
        "2. Добавляете фото, правите текст.\n"
        "3. Нажимаете «✅ Опубликовать» — пост уходит в каналы и на стены ВКонтакте.\n\n"
        "Настройки — «🛠 Админ-панель»."
    )


async def deny(message: Message) -> None:
    await message.answer(DENIED, reply_markup=keyboards.support_inline())


@router.message(CommandStart())
async def start(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not await access.is_admin(message.from_user.id):
        await deny(message)
        return
    settings = await db.get_settings()
    await message.answer(
        greeting(message.from_user.first_name or "друг", settings),
        reply_markup=keyboards.main_menu(),
    )
    await message.answer(
        "🆘 Если что-то сломается или появятся вопросы — поддержка рядом.",
        reply_markup=keyboards.support_inline(),
    )


@router.message(Command("help"))
@router.message(F.text == keyboards.BTN_HELP)
async def help_message(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not await access.is_admin(message.from_user.id):
        await deny(message)
        return
    await message.answer(
        "❓ <b>Помощь</b>\n\n"
        "✍️ <b>Создать пост</b> — выберите: утренний, факт или свой вариант.\n"
        "📋 <b>Мои посты</b> — черновики и очередь: фото, текст, публикация, время.\n"
        "🕗 <b>Автопостинг</b> — время утреннего и дневного поста.\n"
        "🛠 <b>Админ-панель</b> — каналы, ВКонтакте, админы, нейросеть, база знаний, "
        "шаблоны, бренд.\n\n"
        "<b>Команды</b>\n"
        "/new — новый пост\n"
        "/morning — утренний черновик\n"
        "/fact — факт дня\n"
        "/status — состояние бота\n"
        "/support — поддержка\n"
        "/cancel — отменить ввод\n\n"
        "Публикация возможна без фото (до 4096 символов) и с фото (подпись до 1024).",
        reply_markup=keyboards.main_menu(),
    )


async def send_support(message: Message) -> None:
    await message.answer(
        "🆘 <b>Поддержка</b>\n\n"
        "Вопросы, идеи и проблемы — пишите напрямую:\n"
        f"{config.support_url}",
        reply_markup=keyboards.support_inline(),
    )


@router.message(Command("support"))
@router.message(F.text == keyboards.BTN_SUPPORT)
async def support(message: Message, state: FSMContext) -> None:
    await state.clear()
    await send_support(message)


@router.message(Command("status"))
async def status(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not await access.is_admin(message.from_user.id):
        await deny(message)
        return
    settings = await db.get_settings()
    stats = await db.stats()
    cfg = await llm.get_llm()
    by_status = stats["by_status"]
    await message.answer(
        "📊 <b>Статус</b>\n\n"
        f"📢 Каналов: <b>{stats['channels']}</b> · "
        f"📘 Сообществ ВК: <b>{stats.get('vk_groups', 0)}</b>\n"
        f"📚 Материалов: <b>{stats.get('materials', 0)}</b>\n"
        f"👥 Админов: <b>{len(await access.admin_ids())}</b>\n"
        f"🧠 ИИ: <b>{llm.provider_label(cfg['provider'])}</b> · {cfg['model']}\n"
        f"🔑 Ключ: {'задан' if cfg['api_key'] else 'не задан'}\n"
        f"🕗 Автопостинг: <b>{'вкл' if settings.get('autopilot') == '1' else 'выкл'}</b> · "
        f"{settings.get('morning_time')} / {settings.get('fact_time')}\n"
        f"⏭ Следующий запуск: {scheduler.next_run_text(settings)}\n\n"
        f"📝 Черновики: {by_status.get('draft', 0)} · "
        f"запланировано: {by_status.get('approved', 0)} · "
        f"опубликовано: {by_status.get('published', 0)} · "
        f"ошибки: {by_status.get('failed', 0) + by_status.get('unknown', 0)}",
        reply_markup=keyboards.main_menu(),
    )


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not await access.is_admin(message.from_user.id):
        await deny(message)
        return
    await message.answer("Отменено.", reply_markup=keyboards.main_menu())
