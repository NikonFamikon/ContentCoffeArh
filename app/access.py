"""Доступ: владельцы из .env + админы, добавленные в боте."""
from __future__ import annotations

from . import db
from .config import config


async def is_admin(user_id: int | None) -> bool:
    if not user_id:
        return False
    if user_id in config.admin_ids:
        return True
    return await db.get_admin(user_id) is not None


async def is_owner(user_id: int | None) -> bool:
    if not user_id:
        return False
    if user_id in config.admin_ids:
        return True
    admin = await db.get_admin(user_id)
    return bool(admin and admin["is_owner"])


async def admin_ids() -> list[int]:
    ids = list(config.admin_ids)
    for admin in await db.list_admins():
        if admin["user_id"] not in ids:
            ids.append(admin["user_id"])
    return ids
