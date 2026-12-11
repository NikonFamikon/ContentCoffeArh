"""Живая проверка DeepSeek: один утренний пост и один факт. Тратит немного токенов."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, generation  # noqa: E402


async def main() -> None:
    await db.init_db()
    for kind in ("morning", "fact"):
        result = await generation.generate_post(kind)
        print(f"--- {kind}: ai_ok={result['ai_ok']} len={len(result['text'])}")
        print(result["text"])
        if result["error"]:
            print("error:", result["error"])


if __name__ == "__main__":
    asyncio.run(main())
