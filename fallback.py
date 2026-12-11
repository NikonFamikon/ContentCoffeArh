"""Ответ на свободный текст, когда бот не ждёт ввода."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.types import Message

from .. import access, keyboards

router = Router(name="fallback")


@router.message(StateFilter(None), F.text & ~F.text.startswith("/"))
async def unknown_text(message: Message) -> None:
    if not await access.is_admin(message.from_user.id):
        return
    await message.answer(
        "Выберите действие в меню ниже. Чтобы написать пост на свою тему, нажмите «✍️ Создать пост».",
        reply_markup=keyboards.main_menu(),
    )
