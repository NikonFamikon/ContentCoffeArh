"""Быстрые проверки без сети: факты, шаблоны, провайдеры, текстовые утилиты,
ВКонтакте и база знаний.

Запуск: python -X utf8 tests/test_unit.py
"""
from __future__ import annotations

import asyncio
import io
import sys
import zipfile
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import content, db, generation, knowledge, llm, templates, vk  # noqa: E402
from app.config import config  # noqa: E402


def check_facts() -> None:
    assert len(content.FACTS) >= 30, "мало фактов"
    for fact, source in content.FACTS:
        assert source.startswith("http"), source
        assert not generation.ALCOHOL_RE.search(fact), f"алкоголь в факте: {fact}"
    assert len({fact for fact, _ in content.FACTS}) == len(content.FACTS), "дубли фактов"
    assert content.count_facts() == len(content.FACTS)


def check_fallbacks() -> None:
    assert len(content.MORNING_FALLBACKS) >= 8
    for text in content.MORNING_FALLBACKS:
        assert not generation.ALCOHOL_RE.search(text)
        assert 40 <= len(text) <= 700
    text = content.fact_fallback("Тестовый факт", "Ждём вас!")
    assert "Тестовый факт" in text and "Ждём вас!" in text


def check_templates() -> None:
    settings = {
        "brand_name": "1638",
        "brand_tone": "тепло",
        "brand_facts": "кофейня",
        "default_cta": "Ждём!",
        "hashtags": "#кофе",
        "morning_template": "Утро {brand}. {date}",
        "fact_template": "Факт: {fact}. Источник: {source}. {topic}",
    }
    assert templates.build_task("morning", settings, date_text="11.12.2026") == "Утро 1638. 11.12.2026"
    task = templates.build_task("fact", settings, fact="Ф", source="S", date_text="")
    assert task == "Факт: Ф. Источник: S."
    for key in templates.PLACEHOLDERS:
        assert key.startswith("{") and key.endswith("}")


def check_llm_helpers() -> None:
    assert llm.provider_label("deepseek") == "DeepSeek"
    assert llm.normalize_base("https://api.deepseek.com/") == "https://api.deepseek.com"
    assert llm.normalize_base("https://api.openai.com/v1/chat/completions") == "https://api.openai.com/v1"
    assert llm.mask_key("") == "не задан"
    masked = llm.mask_key("sk-1234567890abcdef")
    assert masked.startswith("sk-12") and masked.endswith("cdef") and "..." not in masked
    assert llm.PROVIDERS["deepseek"]["model"] == "deepseek-chat"
    for key, preset in llm.PROVIDERS.items():
        assert preset["label"] and preset["style"] in ("openai", "pollinations")


def check_generation_helpers() -> None:
    assert generation.clean_text("  **Привет** <b>мир</b> https://x.test  ") == "Привет <b>мир</b>"
    assert generation.clean_text('"Доброе утро"') == "Доброе утро"
    for phrase in ("бокал вина", "пивной вкус", "ликёр в латте", "коктейль"):
        assert generation.ALCOHOL_RE.search(phrase), phrase
    for phrase in ("капучино", "чай", "какао", "молоко"):
        assert not generation.ALCOHOL_RE.search(phrase), phrase
    long_text = "Слово. " * 300
    assert len(generation.clean_text(long_text)) <= generation.MAX_CHARS


def check_config() -> None:
    assert config.timezone == "Europe/Moscow"
    assert not config.validate(), config.validate()
    assert config.support_url == "https://t.me/ezzvac"


def check_vk_helpers() -> None:
    assert vk.parse_group_ref("https://vk.com/club123") == "club123"
    assert vk.parse_group_ref("vk.com/public456/") == "public456"
    assert vk.parse_group_ref("https://m.vk.com/coffee1638?w=wall") == "coffee1638"
    assert vk.parse_group_ref("-789") == "789"
    assert vk.parse_group_ref("@club42") == "club42"
    assert vk.parse_group_ref("https://example.com/club1") is None
    assert vk.parse_group_ref("") is None
    assert vk.mask_token("") == "не задан"
    assert vk.mask_token("abcdefghijklmnop").endswith("mnop")
    assert "•" in vk.mask_token("short")
    assert vk.MAX_TEXT >= 15_000
    assert "фото" in vk.token_kind_label("group")
    assert "пользователь" in vk.token_kind_label("user")
    message, code = vk._error_text({"error_code": 214, "error_msg": "Access denied"})
    assert code == 214 and "публикация" in message.lower()
    assert 15 in vk.ERROR_HINTS and 5 in vk.ERROR_HINTS
    assert vk.group_label({"group_id": 42, "name": "", "screen_name": ""}) == "club42"


def check_knowledge_helpers() -> None:
    assert knowledge.chunk_text("") == []
    assert knowledge.tokens("Кофе и капучино") == ["кофе", "капучин"]
    assert "кофе" in knowledge.tokens("кофе")
    text = "\n\n".join(
        f"Абзац {index} про кофе, капучино и раф. " * 8 for index in range(40)
    )
    chunks = knowledge.chunk_text(text)
    assert len(chunks) > 1, len(chunks)
    assert all(len(chunk) <= knowledge.CHUNK_SIZE + knowledge.CHUNK_OVERLAP + 20 for chunk in chunks)
    assert "капучино" in " ".join(chunks)
    title, body = knowledge.extract_document(
        "menu.txt", "Меню кофейни 1638: капучино, латте, раф.".encode("utf-8")
    )
    assert title == "menu" and "капучино" in body

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>Меню 1638: капучино и раф.</w:t></w:r></w:p></w:body>"
        "</w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document_xml)
    title, body = knowledge.extract_document("menu.docx", buffer.getvalue())
    assert title == "menu" and "капучино" in body

    try:
        knowledge.extract_document("photo.jpg", b"\xff\xd8\xff")
    except knowledge.MaterialError:
        pass
    else:
        raise AssertionError("неподдерживаемый формат должен отклоняться")


async def check_knowledge_search() -> None:
    # Отдельная папка в рабочей директории: tempfile под песочницей может
    # оказаться недоступен для потока aiosqlite.
    run_dir = Path(__file__).resolve().parent / "tmp"
    run_dir.mkdir(parents=True, exist_ok=True)
    previous = config.db_path
    config.db_path = run_dir / f"unit_{uuid4().hex[:8]}.sqlite3"
    try:
        await db.init_db()
        material_id, chunks = await knowledge.add_material(
            title="Меню 1638",
            text="В кофейне 1638 есть капучино, латте и раф. Раф готовят со сливками.",
            source="тест",
        )
        assert material_id and chunks >= 1
        results = await knowledge.search("какой раф готовят?")
        assert results and results[0]["title"] == "Меню 1638", results
        block, sources = await knowledge.context_for("капучино")
        assert "капучино" in block.lower() and sources
        assert await knowledge.search("астрофизика") == []
        stats = await knowledge.stats()
        assert stats["materials"] == 1 and stats["chunks"] == chunks

        captured: dict[str, str] = {}
        original_chat = llm.chat

        async def fake_chat(system: str, user: str, **kwargs) -> str:
            captured["system"] = system
            captured["user"] = user
            return "Раф готовят со сливками."

        llm.chat = fake_chat
        try:
            result = await generation.generate_post("custom", topic="раф")
            assert "Материалы базы знаний" in captured["user"], captured["user"]
            assert result["materials"], result
            answer = await generation.answer_from_knowledge("Из чего готовят раф?")
            assert answer["found"] and "сливк" in answer["answer"].lower()
            assert answer["sources"]
            missing = await generation.answer_from_knowledge("Сколько лет Вселенной?")
            assert not missing["found"]
        finally:
            llm.chat = original_chat
    finally:
        # Удаляем только временную базу, к которой относится тест,
        # и лишь потом возвращаем рабочий путь.
        try:
            config.db_path.unlink(missing_ok=True)
            config.db_path.with_name(config.db_path.name + "-wal").unlink(missing_ok=True)
            config.db_path.with_name(config.db_path.name + "-shm").unlink(missing_ok=True)
        except OSError:
            pass
        config.db_path = previous


async def check_vk_publish() -> None:
    calls: list[tuple[str, dict]] = []

    async def fake_api(method: str, params: dict, *, token: str, version: str):
        calls.append((method, params))
        return {"post_id": 55}

    async def fake_settings() -> dict[str, str]:
        return {"token": "test-token", "version": "5.199"}

    original_api, original_settings = vk.api_call, vk.get_settings
    vk.api_call, vk.get_settings = fake_api, fake_settings
    try:
        result = await vk.publish_post({"group_id": 123, "name": "Кофейня"}, "Привет")
    finally:
        vk.api_call, vk.get_settings = original_api, original_settings
    assert result["post_id"] == 55
    assert result["url"] == "https://vk.com/wall-123_55"
    method, params = calls[-1]
    assert method == "wall.post"
    assert params["owner_id"] == -123 and params["from_group"] == 1
    assert params["message"] == "Привет"
    assert params["guid"].startswith("1638-123-")


async def check_vk_photo_required() -> None:
    run_dir = Path(__file__).resolve().parent / "tmp"
    run_dir.mkdir(parents=True, exist_ok=True)
    photo = run_dir / "vk_photo_test.jpg"
    photo.write_bytes(b"\xff\xd8\xff\xe0test")

    calls: list[str] = []

    async def fake_api(method: str, params: dict, *, token: str, version: str):
        calls.append(method)
        return {"post_id": 56}

    async def fake_settings() -> dict[str, str]:
        return {"token": "test-token", "version": "5.199"}

    async def fake_upload(group_id: int, token: str, version: str, path: str) -> str:
        raise vk.VKError("Ключ сообщества не может загружать фото.")

    original_api, original_settings, original_upload = (
        vk.api_call, vk.get_settings, vk.upload_wall_photo,
    )
    vk.api_call, vk.get_settings, vk.upload_wall_photo = (
        fake_api, fake_settings, fake_upload,
    )
    try:
        try:
            await vk.publish_post({"group_id": 123, "name": "Кофейня"},
                                  "Привет", str(photo))
        except vk.VKError as exc:
            assert "Ключ сообщества" in str(exc)
        else:
            raise AssertionError("пост с фото не должен уходить без картинки")
        assert "wall.post" not in calls, calls
    finally:
        vk.api_call, vk.get_settings, vk.upload_wall_photo = (
            original_api, original_settings, original_upload,
        )
        photo.unlink(missing_ok=True)


def main() -> None:
    check_facts()
    check_fallbacks()
    check_templates()
    check_llm_helpers()
    check_generation_helpers()
    check_config()
    check_vk_helpers()
    check_knowledge_helpers()
    asyncio.run(check_vk_publish())
    asyncio.run(check_vk_photo_required())
    asyncio.run(check_knowledge_search())
    print("ALL UNIT TESTS PASSED")


if __name__ == "__main__":
    main()
