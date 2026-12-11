"""Публикация постов на стену сообщества ВКонтакте.

Работает через VK API: wall.post и загрузку фото (photos.getWallUploadServer →
photos.saveWallPhoto). Нужен ключ доступа с правами «Стена» и «Фотографии»:
ключ сообщества или ключ пользователя-администратора сообщества.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import random
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import aiohttp

from . import db
from .config import config

log = logging.getLogger(__name__)
API_URL = "https://api.vk.com/method/"
DEFAULT_VERSION = "5.199"
MAX_TEXT = 16_000
TIMEOUT = 40

ERROR_HINTS = {
    5: "токен неверный или истёк — выпустите новый ключ доступа",
    6: "слишком много запросов — попробуйте позже",
    9: "превышен лимит запросов ВКонтакте — попробуйте позже",
    10: "внутренняя ошибка ВКонтакте — попробуйте ещё раз",
    14: "ВКонтакте требует ввод капчи — повторите позже",
    15: "у токена нет нужных прав: включите «Стена» и «Фотографии»",
    18: "страница удалена или заблокирована",
    27: "ключ сообщества не подходит для этого действия — выпустите ключ с правами «Стена» и «Фотографии»",
    30: "неверный идентификатор сообщества",
    100: "неверные параметры запроса",
    200: "доступ к стене сообщества запрещён — включите стену в настройках",
    203: "доступ к сообществу запрещён",
    214: "публикация запрещена: проверьте, что стена включена и у токена есть права",
    260: "метод недоступен для этого типа токена",
}


class VKError(Exception):
    """Ошибка VK API. transient — сетевая, результат неизвестен."""

    def __init__(self, message: str, *, code: int | None = None, transient: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.transient = transient


def mask_token(token: str) -> str:
    token = (token or "").strip()
    if not token:
        return "не задан"
    if len(token) <= 12:
        return "•••"
    return f"{token[:6]}…{token[-4:]}"


def provider_label() -> str:
    return "ВКонтакте"


async def get_settings() -> dict[str, str]:
    values = await db.get_settings(["vk_token", "vk_api_version", "vk_token_kind"])
    return {
        "token": (values.get("vk_token") or config.vk_token or "").strip(),
        "version": (values.get("vk_api_version") or config.vk_api_version
                    or DEFAULT_VERSION).strip(),
        "kind": (values.get("vk_token_kind") or "").strip(),
    }


def token_kind_label(kind: str) -> str:
    return {
        "user": "пользовательский — фото работают",
        "group": "сообщества — фото не загружаются",
        "unknown": "не удалось определить",
        "none": "не задан",
    }.get(kind or "", "не проверен")


async def detect_token_type(token: str | None = None,
                            version: str | None = None) -> str:
    """Возвращает user / group / unknown.

    VK не даёт ключам сообществ загружать фото (photos.*), поэтому тип ключа
    важен: для постов с картинкой нужен ключ пользователя-администратора.
    """
    settings = await get_settings()
    token = (token or settings["token"] or "").strip()
    version = (version or settings["version"] or DEFAULT_VERSION).strip()
    if not token:
        return "none"
    try:
        response = await api_call("users.get", {}, token=token, version=version)
        if isinstance(response, list) and response:
            return "user"
    except VKError:
        pass
    try:
        response = await api_call("groups.getTokenPermissions", {}, token=token,
                                  version=version)
        if isinstance(response, dict) and "permissions" in response:
            return "group"
    except VKError:
        pass
    return "unknown"


def group_label(group: dict[str, Any]) -> str:
    name = (group.get("name") or "").strip()
    if name:
        return name
    screen = (group.get("screen_name") or "").strip()
    return f"club{screen}" if screen else f"club{group['group_id']}"


def parse_group_ref(raw: str) -> str | None:
    """Принимает ссылку, club123, @club123, -123 или числовой ID."""
    value = (raw or "").strip()
    if not value:
        return None
    value = value.split("?")[0].split("#")[0].strip().rstrip("/")
    lowered = value.lower()
    if lowered.startswith(("http://", "https://")):
        parsed = urlparse(value)
        if "vk.com" not in parsed.netloc.lower() and "vk.ru" not in parsed.netloc.lower():
            return None
        value = parsed.path.strip("/")
    elif lowered.startswith(("vk.com/", "www.vk.com/", "m.vk.com/", "vk.ru/")):
        value = value.split("/", 1)[1]
    value = value.lstrip("@").strip()
    value = value.split("/")[0] if "/" in value else value
    if value.startswith("-"):
        value = value[1:]
    if not value:
        return None
    if value.isdigit():
        return value
    if re.fullmatch(r"(club|public|event)\d+", value, re.IGNORECASE):
        return value.lower()
    if re.fullmatch(r"[A-Za-z0-9_.]+", value):
        return value
    return None


def _error_text(error: dict[str, Any]) -> tuple[str, int]:
    try:
        code = int(error.get("error_code") or 0)
    except (TypeError, ValueError):
        code = 0
    message = str(error.get("error_msg") or "неизвестная ошибка")
    hint = ERROR_HINTS.get(code)
    return (f"{message} — {hint}" if hint else message), code


async def api_call(method: str, params: dict[str, Any], *, token: str,
                   version: str) -> Any:
    payload = {key: str(value) for key, value in params.items() if value is not None}
    payload["access_token"] = token
    payload["v"] = version
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT)) as session:
            async with session.post(API_URL + method, data=payload) as response:
                status = response.status
                raw = await response.text()
    except asyncio.TimeoutError as exc:
        raise VKError("ВКонтакте не ответил за 40 секунд.", transient=True) from exc
    except aiohttp.ClientError as exc:
        raise VKError(f"Сеть недоступна: {exc}", transient=True) from exc

    safe_raw = raw.replace(token, mask_token(token)) if token else raw
    if status != 200:
        raise VKError(f"HTTP {status}: {safe_raw[:200]}", transient=status >= 500)
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise VKError("ВКонтакте вернул не JSON.", transient=True) from exc
    if isinstance(data, dict) and data.get("error"):
        message, code = _error_text(data["error"])
        raise VKError(message, code=code)
    return data.get("response") if isinstance(data, dict) else data


async def upload_wall_photo(group_id: int, token: str, version: str,
                            image_path: str) -> str:
    try:
        server = await api_call(
            "photos.getWallUploadServer", {"group_id": group_id},
            token=token, version=version,
        )
    except VKError as exc:
        if exc.code in (15, 27):
            raise VKError(
                "Ключ сообщества не может загружать фото. Нужен ключ "
                "пользователя-администратора сообщества с правами «Стена» "
                "и «Фотографии».",
                code=exc.code,
            ) from exc
        raise
    upload_url = (server or {}).get("upload_url") if isinstance(server, dict) else ""
    if not upload_url:
        raise VKError("ВКонтакте не выдал адрес для загрузки фото.")
    form = aiohttp.FormData()
    path = Path(image_path)
    try:
        with path.open("rb") as file:
            form.add_field("photo", file, filename=path.name, content_type="image/jpeg")
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=TIMEOUT)
            ) as session:
                async with session.post(upload_url, data=form) as response:
                    status = response.status
                    raw = await response.text()
    except asyncio.TimeoutError as exc:
        raise VKError("Загрузка фото во ВКонтакте не уложилась в 40 секунд.", transient=True) from exc
    except OSError as exc:
        raise VKError(f"Не удалось прочитать фото: {exc}") from exc
    except aiohttp.ClientError as exc:
        raise VKError(f"Сеть недоступна при загрузке фото: {exc}", transient=True) from exc
    if status != 200:
        raise VKError(f"ВКонтакте отклонил загрузку фото (HTTP {status}).", transient=status >= 500)
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise VKError("ВКонтакте вернул не JSON при загрузке фото.", transient=True) from exc
    if not isinstance(payload, dict):
        raise VKError("ВКонтакте вернул неожиданный ответ при загрузке фото.")
    if not payload.get("photo") or payload.get("photo") == "[]":
        raise VKError("ВКонтакте не принял фото: возможно, файл повреждён.")
    try:
        saved = await api_call(
            "photos.saveWallPhoto",
            {
                "group_id": group_id,
                "server": payload.get("server"),
                "photo": payload.get("photo"),
                "hash": payload.get("hash", ""),
            },
            token=token, version=version,
        )
    except VKError as exc:
        if exc.code in (15, 27):
            raise VKError(
                "Ключ сообщества не может сохранить фото на стене. Нужен ключ "
                "пользователя-администратора сообщества с правами «Стена» "
                "и «Фотографии».",
                code=exc.code,
            ) from exc
        raise
    if isinstance(saved, dict):
        saved = saved.get("photos") or saved.get("items") or []
    if not isinstance(saved, list) or not saved:
        raise VKError("ВКонтакте не сохранил фото на стене.")
    photo = saved[0]
    try:
        return f"photo{photo['owner_id']}_{photo['id']}"
    except (KeyError, TypeError) as exc:
        raise VKError("ВКонтакте вернул фото без идентификатора.") from exc


async def publish_post(group: dict[str, Any], text: str, image_path: str | None = None,
                       *, token: str | None = None, version: str | None = None) -> dict[str, Any]:
    """Публикует текст (и фото, если получится) на стене сообщества."""
    settings = await get_settings()
    token = (token or group.get("token") or settings["token"] or "").strip()
    version = (version or settings["version"] or DEFAULT_VERSION).strip()
    if not token:
        raise VKError("Не задан токен ВКонтакте. Откройте «Админ-панель → ВКонтакте».")
    group_id = abs(int(group["group_id"]))
    message = (text or "").strip()
    if not message:
        raise VKError("Текст поста пуст.")
    if len(message) > MAX_TEXT:
        message = message[: MAX_TEXT - 1].rstrip() + "…"

    attachments = ""
    if image_path and Path(image_path).is_file():
        # Если фото прикреплено, пост без него не публикуем: иначе админ
        # получает текстовый пост и не понимает, куда пропала картинка.
        attachments = await upload_wall_photo(group_id, token, version, image_path)
        log.info("ВК: фото %s прикреплено к club%s (%s)",
                 image_path, group_id, attachments)
    elif image_path:
        raise VKError(f"Файл фото не найден: {image_path}")

    params: dict[str, Any] = {
        "owner_id": -group_id,
        "from_group": 1,
        "message": message,
        "guid": f"1638-{group_id}-{random.getrandbits(64):016x}",
    }
    if attachments:
        params["attachments"] = attachments
    response = await api_call("wall.post", params, token=token, version=version)
    post_id = response.get("post_id") if isinstance(response, dict) else None
    if not post_id:
        raise VKError("ВКонтакте не вернул номер опубликованного поста.")
    return {
        "post_id": int(post_id),
        "url": f"https://vk.com/wall-{group_id}_{post_id}",
        "warning": "",
    }


async def resolve_group(ref: str, *, token: str | None = None,
                        version: str | None = None) -> dict[str, Any]:
    settings = await get_settings()
    token = (token or settings["token"] or "").strip()
    version = (version or settings["version"] or DEFAULT_VERSION).strip()
    if not token:
        raise VKError("Сначала задайте токен ВКонтакте.")
    normalized = parse_group_ref(ref)
    if not normalized:
        raise VKError("Не понял ссылку. Пришлите vk.com/club123, club123 или числовой ID.")
    response = await api_call(
        "groups.getById",
        {"group_id": normalized, "fields": "name,screen_name,members_count"},
        token=token, version=version,
    )
    if isinstance(response, dict):
        groups = response.get("groups") or []
    elif isinstance(response, list):
        groups = response
    else:
        groups = []
    if not groups:
        raise VKError("Сообщество не найдено. Проверьте ссылку и права токена.")
    group = groups[0]
    try:
        group_id = abs(int(group.get("id") or 0))
    except (TypeError, ValueError):
        group_id = 0
    if not group_id:
        raise VKError("ВКонтакте не вернул ID сообщества.")
    return {
        "group_id": group_id,
        "name": group.get("name") or f"club{group_id}",
        "screen_name": group.get("screen_name") or "",
        "is_admin": bool(group.get("is_admin")),
        "can_post": group.get("can_post"),
    }


async def test_connection() -> tuple[bool, str]:
    settings = await get_settings()
    if not settings["token"]:
        return False, "❌ Токен ВКонтакте не задан. Нажмите «🔑 Токен» и пришлите ключ."
    groups = await db.list_vk_groups()
    try:
        kind = await detect_token_type(settings["token"], settings["version"])
        await db.set_setting("vk_token_kind", kind)
        kind_line = f"\nТип ключа: <b>{token_kind_label(kind)}</b>."
        if kind == "group":
            kind_line += (
                "\n⚠️ Ключ сообщества публикует только текст. Фото ВКонтакте "
                "не загружает — для картинок нужен ключ пользователя-администратора "
                "с правами «Стена» и «Фотографии»."
            )
        if not groups:
            return True, ("ℹ️ Токен сохранён. Добавьте сообщество кнопкой «➕ Добавить» — "
                          "при добавлении бот проверит токен и доступ к стене.\n"
                          "После этого «📡 Проверить связь» покажет название сообщества."
                          + kind_line)
        info = await resolve_group(str(groups[0]["group_id"]),
                                   token=settings["token"], version=settings["version"])
        photo_line = ""
        try:
            await api_call(
                "photos.getWallUploadServer",
                {"group_id": info["group_id"]},
                token=settings["token"], version=settings["version"],
            )
            photo_line = "\n🖼 Загрузка фото: <b>доступна</b>."
        except VKError as exc:
            photo_line = f"\n🖼 Загрузка фото: <b>недоступна</b> — {html.escape(str(exc))[:200]}"
        return True, (f"✅ ВКонтакте: токен работает.\n"
                      f"Сообщество: <b>{html.escape(info['name'])}</b> · "
                      f"id {info['group_id']}.\n"
                      "Публикация пойдёт на стену этого сообщества."
                      + kind_line + photo_line)
    except Exception as exc:  # noqa: BLE001 — показываем причину администратору
        return False, f"❌ {html.escape(str(exc))}"
