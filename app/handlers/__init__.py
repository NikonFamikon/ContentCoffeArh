"""Роутеры бота. Fallback регистрируется последним."""
from . import admin, common, fallback, posts

ROUTERS = (common.router, posts.router, admin.router, fallback.router)
