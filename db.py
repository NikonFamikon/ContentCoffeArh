"""SQLite: настройки, админы, каналы, посты, доставки, слоты, история."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import aiosqlite

from .config import config
from .templates import DEFAULT_FACT_TEMPLATE, DEFAULT_MORNING_TEMPLATE

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admins (
    user_id   INTEGER PRIMARY KEY,
    username  TEXT NOT NULL DEFAULT '',
    full_name TEXT NOT NULL DEFAULT '',
    is_owner  INTEGER NOT NULL DEFAULT 0,
    added_by  INTEGER,
    added_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS channels (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id  TEXT NOT NULL UNIQUE,
    title    TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    enabled  INTEGER NOT NULL DEFAULT 1,
    morning  INTEGER NOT NULL DEFAULT 1,
    fact     INTEGER NOT NULL DEFAULT 1,
    custom   INTEGER NOT NULL DEFAULT 1,
    added_by INTEGER,
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS posts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    kind         TEXT NOT NULL DEFAULT 'custom',
    topic        TEXT NOT NULL DEFAULT '',
    text         TEXT NOT NULL DEFAULT '',
    image_path   TEXT,
    status       TEXT NOT NULL DEFAULT 'draft',
    scheduled_at TEXT,
    published_at TEXT,
    error        TEXT,
    approved_by  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_posts_status ON posts(status, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_posts_kind ON posts(kind, id);
CREATE TABLE IF NOT EXISTS deliveries (
    post_id    INTEGER NOT NULL,
    chat_id    TEXT NOT NULL,
    message_id INTEGER,
    status     TEXT NOT NULL,
    error      TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (post_id, chat_id)
);
CREATE TABLE IF NOT EXISTS history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    post_id    INTEGER,
    action     TEXT NOT NULL,
    payload    TEXT
);
CREATE TABLE IF NOT EXISTS slots (
    slot       TEXT PRIMARY KEY,
    post_id    INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS facts_used (
    hash    TEXT PRIMARY KEY,
    used_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vk_groups (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL UNIQUE,
    name     TEXT NOT NULL DEFAULT '',
    token    TEXT NOT NULL DEFAULT '',
    enabled  INTEGER NOT NULL DEFAULT 1,
    morning  INTEGER NOT NULL DEFAULT 1,
    fact     INTEGER NOT NULL DEFAULT 1,
    custom   INTEGER NOT NULL DEFAULT 1,
    added_by INTEGER,
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS materials (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    title    TEXT NOT NULL DEFAULT '',
    source   TEXT NOT NULL DEFAULT '',
    content  TEXT NOT NULL DEFAULT '',
    chars    INTEGER NOT NULL DEFAULT 0,
    enabled  INTEGER NOT NULL DEFAULT 1,
    added_by INTEGER,
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS material_chunks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    material_id INTEGER NOT NULL,
    chunk_no    INTEGER NOT NULL,
    content     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_material_chunks_material ON material_chunks(material_id);
"""

DEFAULT_SETTINGS: dict[str, str] = {
    "brand_name": "1638",
    "brand_tone": "тёплый, дружелюбный, живой; короткие абзацы, без канцелярита и пафоса",
    "brand_facts": "Кофейня 1638. Готовим кофе, капучино, латте, чай и какао. Бариста работает за стойкой.",
    "default_cta": "Ждём вас в 1638!",
    "hashtags": "#кофейня1638 #кофе",
    "signature": "",
    "morning_template": DEFAULT_MORNING_TEMPLATE,
    "fact_template": DEFAULT_FACT_TEMPLATE,
    "llm_provider": config.llm_provider,
    "llm_base_url": config.llm_base_url,
    "llm_api_key": config.llm_api_key,
    "llm_model": config.llm_model,
    "llm_max_tokens": str(config.llm_max_tokens),
    "morning_time": config.morning_time,
    "fact_time": config.fact_time,
    "autopilot": "1",
    "vk_token": config.vk_token,
    "vk_api_version": config.vk_api_version,
    "vk_token_kind": "",
    "kb_enabled": "1",
}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@asynccontextmanager
async def conn():
    path: Path = config.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    db = await aiosqlite.connect(path)
    db.row_factory = aiosqlite.Row
    try:
        await db.execute("PRAGMA journal_mode=WAL")
        await db.executescript(SCHEMA)
        yield db
    finally:
        await db.close()


async def init_db() -> None:
    async with conn() as db:
        for key, value in DEFAULT_SETTINGS.items():
            await db.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO NOTHING",
                (key, str(value)),
            )
        for user_id in config.admin_ids:
            await db.execute(
                """INSERT INTO admins(user_id, is_owner, added_at) VALUES(?, 1, ?)
                   ON CONFLICT(user_id) DO UPDATE SET is_owner=1""",
                (user_id, utcnow()),
            )
        if config.channel_id:
            await db.execute(
                """INSERT INTO channels(chat_id, title, added_at) VALUES(?, '', ?)
                   ON CONFLICT(chat_id) DO NOTHING""",
                (config.channel_id, utcnow()),
            )
        group_id = str(config.vk_group_id or "").strip().lstrip("-")
        if group_id.isdigit():
            await db.execute(
                """INSERT INTO vk_groups(group_id, added_at) VALUES(?, ?)
                   ON CONFLICT(group_id) DO NOTHING""",
                (int(group_id), utcnow()),
            )
        await db.commit()


# ------------------------------- settings ----------------------------------
async def get_setting(key: str, default: str = "") -> str:
    async with conn() as db:
        cur = await db.execute("SELECT value FROM settings WHERE key=?", (key,))
        row = await cur.fetchone()
    return row["value"] if row else default


async def get_settings(keys: Iterable[str] | None = None) -> dict[str, str]:
    async with conn() as db:
        cur = await db.execute("SELECT key, value FROM settings")
        rows = await cur.fetchall()
    data = {row["key"]: row["value"] for row in rows}
    return {key: data.get(key, "") for key in keys} if keys is not None else data


async def set_setting(key: str, value: str) -> None:
    async with conn() as db:
        if key == "signature":
            cur = await db.execute("SELECT value FROM settings WHERE key='signature'")
            previous = await cur.fetchone()
            if (previous["value"] if previous else "") != value:
                await db.execute(
                    "UPDATE posts SET status='draft', scheduled_at=NULL, updated_at=? WHERE status='approved'",
                    (utcnow(),),
                )
        await db.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        await db.commit()


# -------------------------------- admins -----------------------------------
async def list_admins() -> list[dict[str, Any]]:
    async with conn() as db:
        cur = await db.execute("SELECT * FROM admins ORDER BY is_owner DESC, added_at ASC")
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def get_admin(user_id: int) -> dict[str, Any] | None:
    async with conn() as db:
        cur = await db.execute("SELECT * FROM admins WHERE user_id=?", (user_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def add_admin(user_id: int, *, username: str = "", full_name: str = "",
                    is_owner: int = 0, added_by: int | None = None) -> None:
    async with conn() as db:
        await db.execute(
            """INSERT INTO admins(user_id, username, full_name, is_owner, added_by, added_at)
               VALUES(?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                 username=excluded.username, full_name=excluded.full_name,
                 is_owner=MAX(admins.is_owner, excluded.is_owner)""",
            (user_id, username, full_name, is_owner, added_by, utcnow()),
        )
        await db.commit()


async def remove_admin(user_id: int) -> bool:
    async with conn() as db:
        cur = await db.execute("DELETE FROM admins WHERE user_id=? AND is_owner=0", (user_id,))
        await db.commit()
        return cur.rowcount == 1


# ------------------------------- channels ----------------------------------
async def list_channels(enabled_only: bool = False) -> list[dict[str, Any]]:
    query = "SELECT * FROM channels"
    if enabled_only:
        query += " WHERE enabled=1"
    query += " ORDER BY id ASC"
    async with conn() as db:
        cur = await db.execute(query)
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def channels_for_kind(kind: str) -> list[dict[str, Any]]:
    column = {"morning": "morning", "fact": "fact"}.get(kind, "custom")
    async with conn() as db:
        cur = await db.execute(
            f"SELECT * FROM channels WHERE enabled=1 AND {column}=1 ORDER BY id ASC"
        )
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def add_channel(chat_id: str, title: str, username: str, added_by: int | None) -> int:
    async with conn() as db:
        await db.execute(
            """INSERT INTO channels(chat_id, title, username, added_by, added_at)
               VALUES(?, ?, ?, ?, ?)
               ON CONFLICT(chat_id) DO UPDATE SET
                 title=excluded.title, username=excluded.username, enabled=1""",
            (chat_id, title, username, added_by, utcnow()),
        )
        await db.commit()
        cur = await db.execute("SELECT id FROM channels WHERE chat_id=?", (chat_id,))
        row = await cur.fetchone()
        return int(row["id"])


async def update_channel(channel_id: int, **fields: Any) -> None:
    allowed = {"enabled", "morning", "fact", "custom", "title", "username"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    cols = ", ".join(f"{key}=?" for key in fields)
    async with conn() as db:
        await db.execute(f"UPDATE channels SET {cols} WHERE id=?", (*fields.values(), channel_id))
        await db.commit()


async def remove_channel(channel_id: int) -> None:
    async with conn() as db:
        await db.execute("DELETE FROM channels WHERE id=?", (channel_id,))
        await db.commit()


# ------------------------------- vk groups ---------------------------------
async def list_vk_groups(enabled_only: bool = False) -> list[dict[str, Any]]:
    query = "SELECT * FROM vk_groups"
    if enabled_only:
        query += " WHERE enabled=1"
    query += " ORDER BY id ASC"
    async with conn() as db:
        cur = await db.execute(query)
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def vk_groups_for_kind(kind: str) -> list[dict[str, Any]]:
    column = {"morning": "morning", "fact": "fact"}.get(kind, "custom")
    async with conn() as db:
        cur = await db.execute(
            f"SELECT * FROM vk_groups WHERE enabled=1 AND {column}=1 ORDER BY id ASC"
        )
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def add_vk_group(group_id: int, name: str, token: str, added_by: int | None) -> int:
    async with conn() as db:
        await db.execute(
            """INSERT INTO vk_groups(group_id, name, token, added_by, added_at)
               VALUES(?, ?, ?, ?, ?)
               ON CONFLICT(group_id) DO UPDATE SET
                 name=excluded.name, token=excluded.token, enabled=1""",
            (int(group_id), name, token, added_by, utcnow()),
        )
        await db.commit()
        cur = await db.execute("SELECT id FROM vk_groups WHERE group_id=?", (int(group_id),))
        row = await cur.fetchone()
        return int(row["id"])


async def update_vk_group(group_id: int, **fields: Any) -> None:
    allowed = {"enabled", "morning", "fact", "custom", "name", "token"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    cols = ", ".join(f"{key}=?" for key in fields)
    async with conn() as db:
        await db.execute(
            f"UPDATE vk_groups SET {cols} WHERE group_id=?", (*fields.values(), int(group_id))
        )
        await db.commit()


async def remove_vk_group(group_id: int) -> None:
    async with conn() as db:
        await db.execute("DELETE FROM vk_groups WHERE group_id=?", (int(group_id),))
        await db.commit()


async def has_publish_target(kind: str) -> bool:
    return bool(await channels_for_kind(kind)) or bool(await vk_groups_for_kind(kind))


# -------------------------------- materials --------------------------------
async def add_material(*, title: str, source: str, content: str, chunks: list[str],
                       added_by: int | None) -> int:
    async with conn() as db:
        cur = await db.execute(
            """INSERT INTO materials(title, source, content, chars, added_by, added_at)
               VALUES(?, ?, ?, ?, ?, ?)""",
            (title, source, content, len(content), added_by, utcnow()),
        )
        material_id = int(cur.lastrowid)
        await db.executemany(
            "INSERT INTO material_chunks(material_id, chunk_no, content) VALUES(?, ?, ?)",
            [(material_id, index, chunk) for index, chunk in enumerate(chunks)],
        )
        await db.commit()
        return material_id


async def list_materials(limit: int = 200) -> list[dict[str, Any]]:
    async with conn() as db:
        cur = await db.execute("SELECT * FROM materials ORDER BY id DESC LIMIT ?", (limit,))
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def get_material(material_id: int) -> dict[str, Any] | None:
    async with conn() as db:
        cur = await db.execute("SELECT * FROM materials WHERE id=?", (material_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def set_material_enabled(material_id: int, enabled: int) -> None:
    async with conn() as db:
        await db.execute("UPDATE materials SET enabled=? WHERE id=?", (enabled, material_id))
        await db.commit()


async def remove_material(material_id: int) -> None:
    async with conn() as db:
        await db.execute("DELETE FROM material_chunks WHERE material_id=?", (material_id,))
        await db.execute("DELETE FROM materials WHERE id=?", (material_id,))
        await db.commit()


async def clear_materials() -> None:
    async with conn() as db:
        await db.execute("DELETE FROM material_chunks")
        await db.execute("DELETE FROM materials")
        await db.commit()


async def material_chunks(enabled_only: bool = True) -> list[dict[str, Any]]:
    query = """SELECT c.id, c.material_id, c.chunk_no, c.content,
                      m.title, m.source, m.enabled
               FROM material_chunks c JOIN materials m ON m.id = c.material_id"""
    if enabled_only:
        query += " WHERE m.enabled=1"
    query += " ORDER BY c.material_id ASC, c.chunk_no ASC"
    async with conn() as db:
        cur = await db.execute(query)
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def material_stats() -> dict[str, Any]:
    async with conn() as db:
        cur = await db.execute("SELECT COUNT(*) AS count, COALESCE(SUM(chars), 0) AS chars FROM materials")
        row = await cur.fetchone()
        cur = await db.execute("SELECT COUNT(*) AS count FROM material_chunks")
        chunks = (await cur.fetchone())["count"]
        cur = await db.execute("SELECT COUNT(*) AS count FROM materials WHERE enabled=1")
        enabled = (await cur.fetchone())["count"]
    return {"materials": row["count"], "chars": row["chars"], "chunks": chunks, "enabled": enabled}


# --------------------------------- posts -----------------------------------
async def create_post(*, text: str = "", kind: str = "custom", topic: str = "",
                      status: str = "draft", image_path: str | None = None,
                      scheduled_at: str | None = None) -> int:
    now = utcnow()
    async with conn() as db:
        cur = await db.execute(
            """INSERT INTO posts(created_at, updated_at, kind, topic, text, status, image_path, scheduled_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
            (now, now, kind, topic, text, status, image_path, scheduled_at),
        )
        await db.commit()
        return int(cur.lastrowid)


async def update_post(post_id: int, **fields: Any) -> None:
    allowed = {"text", "image_path", "status", "scheduled_at", "published_at",
               "error", "topic", "approved_by"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    fields["updated_at"] = utcnow()
    cols = ", ".join(f"{key}=?" for key in fields)
    async with conn() as db:
        await db.execute(f"UPDATE posts SET {cols} WHERE id=?", (*fields.values(), post_id))
        await db.commit()


async def get_post(post_id: int) -> dict[str, Any] | None:
    async with conn() as db:
        cur = await db.execute("SELECT * FROM posts WHERE id=?", (post_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_posts(limit: int = 10, statuses: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM posts"
    params: list[Any] = []
    if statuses:
        query += f" WHERE status IN ({','.join('?' for _ in statuses)})"
        params.extend(statuses)
    query += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    async with conn() as db:
        cur = await db.execute(query, params)
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def due_posts(now_iso: str) -> list[dict[str, Any]]:
    async with conn() as db:
        cur = await db.execute(
            """SELECT * FROM posts WHERE status='approved' AND scheduled_at IS NOT NULL
               AND scheduled_at<=? ORDER BY scheduled_at ASC""",
            (now_iso,),
        )
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def next_scheduled() -> dict[str, Any] | None:
    async with conn() as db:
        cur = await db.execute(
            """SELECT * FROM posts WHERE status IN ('approved','pending') AND scheduled_at IS NOT NULL
               ORDER BY scheduled_at ASC LIMIT 1"""
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def claim_post(post_id: int) -> bool:
    async with conn() as db:
        cur = await db.execute(
            """UPDATE posts SET status='publishing', updated_at=?
               WHERE id=? AND status IN ('draft','pending','approved','failed')""",
            (utcnow(), post_id),
        )
        await db.commit()
        return cur.rowcount == 1


async def save_delivery(post_id: int, chat_id: str, message_id: int | None,
                        status: str, error: str = "") -> None:
    async with conn() as db:
        await db.execute(
            """INSERT INTO deliveries(post_id, chat_id, message_id, status, error, created_at)
               VALUES(?, ?, ?, ?, ?, ?)
               ON CONFLICT(post_id, chat_id) DO UPDATE SET
                 message_id=excluded.message_id, status=excluded.status,
                 error=excluded.error, created_at=excluded.created_at""",
            (post_id, chat_id, message_id, status, error[:500], utcnow()),
        )
        await db.commit()


async def stats() -> dict[str, Any]:
    async with conn() as db:
        cur = await db.execute("SELECT status, COUNT(*) AS count FROM posts GROUP BY status")
        by_status = {row["status"]: row["count"] for row in await cur.fetchall()}
        cur = await db.execute("SELECT COUNT(*) AS count FROM deliveries WHERE status='ok'")
        delivered = (await cur.fetchone())["count"]
        cur = await db.execute(
            "SELECT * FROM posts WHERE status='published' ORDER BY published_at DESC LIMIT 1"
        )
        last = await cur.fetchone()
        cur = await db.execute("SELECT COUNT(*) AS count FROM channels WHERE enabled=1")
        channels = (await cur.fetchone())["count"]
        cur = await db.execute("SELECT COUNT(*) AS count FROM vk_groups WHERE enabled=1")
        vk_groups = (await cur.fetchone())["count"]
        cur = await db.execute("SELECT COUNT(*) AS count FROM materials")
        materials = (await cur.fetchone())["count"]
    return {
        "by_status": by_status,
        "delivered": delivered,
        "last_published": dict(last) if last else None,
        "channels": channels,
        "vk_groups": vk_groups,
        "materials": materials,
    }


def status_label(status: str) -> str:
    return {
        "draft": "черновик",
        "pending": "ждёт одобрения",
        "approved": "запланирован",
        "publishing": "публикуется",
        "published": "опубликован",
        "failed": "ошибка",
        "unknown": "неизвестно",
        "deleted": "удалён",
    }.get(status, status)


# -------------------------------- slots ------------------------------------
async def claim_slot(slot: str) -> bool:
    async with conn() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO slots(slot, created_at) VALUES(?, ?)", (slot, utcnow())
        )
        await db.commit()
        return cur.rowcount == 1


async def finish_slot(slot: str, post_id: int | None) -> None:
    async with conn() as db:
        await db.execute("UPDATE slots SET post_id=? WHERE slot=?", (post_id, slot))
        await db.commit()


# -------------------------------- facts ------------------------------------
async def used_fact_hashes() -> set[str]:
    async with conn() as db:
        cur = await db.execute("SELECT hash FROM facts_used")
        rows = await cur.fetchall()
    return {row["hash"] for row in rows}


async def mark_fact_used(fact_hash: str) -> None:
    async with conn() as db:
        await db.execute(
            "INSERT OR IGNORE INTO facts_used(hash, used_at) VALUES(?, ?)", (fact_hash, utcnow())
        )
        await db.commit()


async def reset_facts() -> None:
    async with conn() as db:
        await db.execute("DELETE FROM facts_used")
        await db.commit()


# ------------------------------- history -----------------------------------
async def log_action(post_id: int | None, action: str, payload: dict[str, Any] | None = None) -> None:
    async with conn() as db:
        await db.execute(
            "INSERT INTO history(created_at, post_id, action, payload) VALUES(?, ?, ?, ?)",
            (utcnow(), post_id, action, json.dumps(payload or {}, ensure_ascii=False)),
        )
        await db.commit()
