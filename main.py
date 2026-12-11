"""Запуск бота кофейни 1638."""
from __future__ import annotations

import asyncio
import logging
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from . import db, scheduler
from .config import config
from .handlers import ROUTERS
from .instance import single_instance

log = logging.getLogger("bot")

COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="new", description="Новый пост"),
    BotCommand(command="morning", description="Утренний черновик"),
    BotCommand(command="fact", description="Факт дня"),
    BotCommand(command="status", description="Состояние бота"),
    BotCommand(command="admin", description="Админ-панель"),
    BotCommand(command="support", description="Поддержка"),
    BotCommand(command="cancel", description="Отменить ввод"),
]


def setup_logging() -> None:
    log_dir = config.db_path.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    handlers.append(RotatingFileHandler(log_dir / "bot.log", maxBytes=2_000_000,
                                        backupCount=3, encoding="utf-8"))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


async def run_bot() -> None:
    problems = config.validate()
    if problems:
        raise SystemExit("Проверьте .env: " + "; ".join(problems))
    await db.init_db()
    bot = Bot(config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dispatcher = Dispatcher(storage=MemoryStorage())
    for router in ROUTERS:
        dispatcher.include_router(router)
    task = asyncio.create_task(scheduler.scheduler_loop(bot))
    try:
        try:
            await bot.set_my_commands(COMMANDS)
        except Exception:
            log.warning("Не удалось обновить список команд — работаю дальше.", exc_info=True)
        log.info("Бот запущен. Админы: %s", ", ".join(map(str, config.admin_ids)))
        await dispatcher.start_polling(bot, allowed_updates=["message", "callback_query"])
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await bot.session.close()


def run() -> None:
    setup_logging()
    with single_instance(config.db_path.parent / "bot.lock"):
        try:
            asyncio.run(run_bot())
        except KeyboardInterrupt:
            log.info("Остановлено пользователем.")
