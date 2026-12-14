import asyncio
import re
from pathlib import Path
from sqlalchemy import text
from app.core.database import engine

BASE = Path(__file__).resolve().parent


async def clean_db_presets():
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE saved_filters SET okr_codes = NULL WHERE preset_key IS NOT NULL")
        )
    print("OK: жесткие коды ОКРБ очищены у базовых пресетов в БД")


def fix_html_and_db_echo():
    # 1. Делаем лог терминала чистым (без спама SQL-запросов)
    db_file = BASE / "app" / "core" / "database.py"
    if db_file.exists():
        db_txt = db_file.read_text(encoding="utf-8")
        if "echo=True" in db_txt:
            db_txt = db_txt.replace("echo=True", "echo=False")
            db_file.write_text(db_txt, encoding="utf-8")
            print("OK: отключен лишний SQL-спам в терминале (echo=False)")

    # 2. Проверяем и чиним синтаксис в static/index.html
    html_file = BASE / "static" / "index.html"
    if html_file.exists():
        h = html_file.read_text(encoding="utf-8")
        # Исправляем потерянные пустые скобки массивов, если они остались
        h = re.sub(r"(\b(?:var|const|let)\s+\w+\s*=\s*);", r"\1 [];", h)
        h = re.sub(r"(\|\|\s*);", r"\1 [];", h)
        h = h.replace("(map[containerId] ||).", "(map[containerId] || []).")
        html_file.write_text(h, encoding="utf-8")
        print("OK: проверен синтаксис JS в static/index.html")


if __name__ == "__main__":
    fix_html_and_db_echo()
    asyncio.run(clean_db_presets())
