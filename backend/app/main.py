import sys
import asyncio

# ИСПРАВЛЕНИЕ ДЛЯ WINDOWS: Playwright требует ProactorEventLoop для subprocess
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

import importlib
import pkgutil
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

import app.models as models_pkg
from app.core.database import Base, engine

for _, module_name, _ in pkgutil.iter_modules(models_pkg.__path__):
    importlib.import_module(f"app.models.{module_name}")

from app.api.v1 import filters, tenders


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Добавляем недостающие колонки (безопасно — IF NOT EXISTS)
        await conn.execute(text("ALTER TABLE saved_filters ADD COLUMN IF NOT EXISTS preset_key VARCHAR(64);"))
        await conn.execute(text("ALTER TABLE saved_filters ADD COLUMN IF NOT EXISTS user_id INTEGER;"))
        await conn.execute(text("ALTER TABLE saved_filters ADD COLUMN IF NOT EXISTS tender_types TEXT;"))
        await conn.execute(text("ALTER TABLE saved_filters ADD COLUMN IF NOT EXISTS statuses TEXT;"))
        await conn.execute(text("ALTER TABLE saved_filters ADD COLUMN IF NOT EXISTS financing_sources TEXT;"))
    yield


app = FastAPI(title="ЗакупкиPro.Бел", lifespan=lifespan)

app.include_router(tenders.router, prefix="/api/v1")
app.include_router(filters.router, prefix="/api/v1")

app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def index():
    return FileResponse("static/index.html")