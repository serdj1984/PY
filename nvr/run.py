"""Запуск сервера видеонаблюдения."""

from __future__ import annotations

import uvicorn

from app import config

if __name__ == "__main__":
    config.ensure_dirs()
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, reload=False)
