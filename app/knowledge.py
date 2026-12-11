"""База знаний: загрузка материалов, фрагменты и поиск для ответов ИИ.

Материалы хранятся в SQLite, режутся на небольшие фрагменты и ищутся
лексическим поиском (BM25-подобная оценка). Внешних сервисов и эмбеддингов
не требуется: база работает локально и без дополнительных ключей.
"""
from __future__ import annotations

import io
import json
import math
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from . import db

CHUNK_SIZE = 900
CHUNK_OVERLAP = 150
MAX_CONTEXT_CHARS = 4000
MAX_TEXT_CHARS = 200_000
MAX_FILE_BYTES = 2 * 1024 * 1024
TITLE_LIMIT = 120
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".yml", ".yaml"}
ALLOWED_EXTENSIONS = TEXT_EXTENSIONS | {".docx"}

WORD_RE = re.compile(r"[a-zа-яё0-9]+", re.IGNORECASE)
SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")

STOPWORDS = frozenset(
    "и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по "
    "только ее мне было вот от меня еще нет о из ему теперь когда даже ну вдруг ли если "
    "уже или ни быть был него до вас нибудь опять уж вам ведь там потом себя ничего ей "
    "может они тут где есть надо ней для мы тебя их чем была сам чтоб без будто чего раз "
    "тоже себе под будет ж тогда кто этот того потому этого какой совсем ним здесь этом "
    "один почти мой тем чтобы нее сейчас были куда зачем сказать всех никогда сегодня "
    "можно при нашем наших ваш ваши ваше наш наша наши это эта эти тот та те так также "
    "кроме между через после перед около более менее очень самый самая самое такие такой "
    "такая такое какие какая какое который которая которое которые чей чья чье чьи весь "
    "вся всё все свои своя своё свой своих своим вашего вашей нашего нашей".split()
)

ENDINGS = tuple(sorted({
    "иями", "ями", "ами", "ыми", "ими", "ого", "его", "ому", "ему", "иях", "ях", "ах",
    "ов", "ев", "ий", "ый", "ая", "ое", "ые", "ых", "их", "ам", "ям", "ом", "ем", "ия",
    "ию", "ии", "ей", "ой", "ую", "юю", "ться", "тся", "ешь", "ете", "ем", "ет", "ут",
    "ют", "ал", "ала", "али", "ать", "ять", "ить", "ние", "ния", "ний", "нию", "ость",
    "ости", "остью", "а", "я", "ы", "и", "о", "е", "у", "ю", "ь",
}, key=len, reverse=True))


class MaterialError(Exception):
    pass


# ------------------------------- утилиты ----------------------------------
def normalize_text(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def title_from_text(text: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line[:TITLE_LIMIT]
    return "Материал"


def _stem(word: str) -> str:
    if len(word) <= 4:
        return word
    for ending in ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def tokens(text: str) -> list[str]:
    words = WORD_RE.findall(normalize_text(text).lower().replace("ё", "е"))
    return [_stem(word) for word in words if len(word) >= 3 and word not in STOPWORDS]


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = normalize_text(text)
    if not text:
        return []
    units: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= size:
            units.append(paragraph)
            continue
        current = ""
        for sentence in SENTENCE_RE.split(paragraph):
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(sentence) > size:
                if current:
                    units.append(current)
                    current = ""
                units.extend(sentence[i:i + size] for i in range(0, len(sentence), size))
            elif not current:
                current = sentence
            elif len(current) + len(sentence) + 1 <= size:
                current = f"{current} {sentence}"
            else:
                units.append(current)
                current = sentence
        if current:
            units.append(current)

    chunks: list[str] = []
    current = ""
    for unit in units:
        if not current:
            current = unit
        elif len(current) + len(unit) + 2 <= size:
            current = f"{current}\n\n{unit}"
        else:
            chunks.append(current)
            tail = current[-overlap:].strip() if overlap else ""
            current = f"{tail}\n\n{unit}".strip() if tail else unit
    if current:
        chunks.append(current)
    return [chunk for chunk in chunks if chunk.strip()]


# ----------------------------- загрузка файлов -----------------------------
def _decode(data: bytes) -> str:
    if b"\x00" in data[:4000]:
        raise MaterialError("Похоже, это не текстовый файл.")
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise MaterialError("Не удалось прочитать текст: нужна кодировка UTF-8 или Windows-1251.")


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            xml = archive.read("word/document.xml")
    except Exception as exc:  # noqa: BLE001 — повреждённый DOCX
        raise MaterialError("Не удалось прочитать DOCX. Пришлите .txt или .md.") from exc
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise MaterialError("DOCX повреждён: не удалось разобрать документ.") from exc
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for paragraph in root.iter(f"{namespace}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{namespace}t"))
        paragraphs.append(text)
    return "\n".join(paragraphs)


def extract_document(filename: str, data: bytes) -> tuple[str, str]:
    """Возвращает (заголовок, текст) из загруженного файла."""
    name = Path(filename or "материал").name
    extension = Path(name).suffix.lower()
    if len(data) > MAX_FILE_BYTES:
        raise MaterialError("Файл больше 2 МБ — загрузите материал частями.")
    if extension not in ALLOWED_EXTENSIONS:
        raise MaterialError("Поддерживаются .txt, .md, .csv, .json, .log и .docx.")
    if extension == ".docx":
        text = _docx_text(data)
    elif extension == ".json":
        try:
            text = json.dumps(json.loads(_decode(data)), ensure_ascii=False, indent=2)
        except (ValueError, TypeError):
            text = _decode(data)
    else:
        text = _decode(data)
    text = normalize_text(text)
    if len(text) < 20:
        raise MaterialError("В файле слишком мало текста (меньше 20 символов).")
    return (Path(name).stem[:TITLE_LIMIT] or "Материал"), text


# ------------------------------- хранение ----------------------------------
async def add_material(*, title: str, text: str, source: str = "",
                       added_by: int | None = None) -> tuple[int, int]:
    text = normalize_text(text)
    if len(text) < 20:
        raise MaterialError("Материал слишком короткий — нужно хотя бы 20 символов.")
    if len(text) > MAX_TEXT_CHARS:
        raise MaterialError(
            f"Материал больше {MAX_TEXT_CHARS:,} символов. Загрузите его частями."
            .replace(",", " ")
        )
    chunks = chunk_text(text)
    if not chunks:
        raise MaterialError("Не удалось разбить материал на фрагменты.")
    material_id = await db.add_material(
        title=(title.strip() or title_from_text(text))[:TITLE_LIMIT],
        source=source.strip()[:300],
        content=text,
        chunks=chunks,
        added_by=added_by,
    )
    return material_id, len(chunks)


# --------------------------------- поиск -----------------------------------
def _score_chunks(query: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    query_tokens = tokens(query)
    if not query_tokens:
        return []
    documents = [tokens(row["content"]) for row in rows]
    titles = [set(tokens(row.get("title") or "")) for row in rows]
    total = len(rows)
    frequencies: Counter[str] = Counter()
    for document in documents:
        frequencies.update(set(document))
    average = (sum(len(document) for document in documents) / total) or 1.0
    query_norm = normalize_text(query).lower().replace("ё", "е")
    unique_query = set(query_tokens)

    scored: list[dict[str, Any]] = []
    for row, document, title_tokens in zip(rows, documents, titles):
        if not document:
            continue
        counts = Counter(document)
        length = len(document)
        score = 0.0
        for token in unique_query:
            frequency = counts.get(token, 0)
            if not frequency:
                continue
            document_frequency = frequencies.get(token, 0)
            inverse = math.log(1 + (total - document_frequency + 0.5) / (document_frequency + 0.5))
            score += inverse * (frequency * 2.2) / (
                frequency + 1.2 * (0.25 + 0.75 * length / average)
            )
        score += sum(0.8 for token in unique_query if token in title_tokens)
        content_norm = normalize_text(row["content"]).lower().replace("ё", "е")
        if len(query_norm) >= 3 and query_norm in content_norm:
            score += 2.0
        if score > 0:
            scored.append({
                "material_id": row["material_id"],
                "title": row.get("title") or "Материал",
                "source": row.get("source") or "",
                "content": row["content"],
                "score": round(score, 3),
            })
    scored.sort(key=lambda item: item["score"], reverse=True)

    # Не больше двух фрагментов из одного материала — так ответ разнообразнее.
    result: list[dict[str, Any]] = []
    per_material: Counter[int] = Counter()
    for item in scored:
        if per_material[item["material_id"]] >= 2:
            continue
        result.append(item)
        per_material[item["material_id"]] += 1
    return result


async def search(query: str, limit: int = 4) -> list[dict[str, Any]]:
    query = (query or "").strip()
    if not query:
        return []
    rows = await db.material_chunks(enabled_only=True)
    if not rows:
        return []
    return _score_chunks(query, rows)[: max(1, limit)]


def build_context(results: list[dict[str, Any]], max_chars: int = MAX_CONTEXT_CHARS) -> str:
    blocks: list[str] = []
    used = 0
    for index, item in enumerate(results, start=1):
        title = item.get("title") or "Материал"
        block = f"[{index}] {title}:\n{item['content']}".strip()
        if used + len(block) > max_chars and blocks:
            break
        blocks.append(block[: max_chars - used])
        used += len(block)
        if used >= max_chars:
            break
    return "\n\n".join(blocks)


def sources(results: list[dict[str, Any]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    result = []
    for item in results:
        key = (item.get("title") or "", item.get("source") or "")
        if key in seen:
            continue
        seen.add(key)
        result.append({"title": key[0], "source": key[1]})
    return result


async def context_for(query: str, limit: int = 4,
                      max_chars: int = MAX_CONTEXT_CHARS) -> tuple[str, list[dict[str, str]]]:
    results = await search(query, limit=limit)
    if not results:
        return "", []
    return build_context(results, max_chars=max_chars), sources(results)


async def stats() -> dict[str, Any]:
    return await db.material_stats()
