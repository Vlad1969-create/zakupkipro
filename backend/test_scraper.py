import sys
import asyncio
import logging

# ИСПРАВЛЕНИЕ ДЛЯ WINDOWS
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from scrapers.goszakupki import GoszakupkiScraper
from app.core.database import async_session_maker
from app.services.tender_service import save_tender_to_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


async def main():
    logger.info("=" * 60)
    logger.info("🚀 Тестовый парсинг goszakupki.by")
    logger.info("=" * 60)

    scraper = GoszakupkiScraper(
        keywords=["кабельн"],
        pages_per_query=1,
        download_files=True,
    )

    results = await scraper.run()
    logger.info(f"📊 Найдено закупок: {len(results)}")

    if not results:
        logger.warning("⚠️ Закупок не найдено. Возможно, IP заблокирован.")
        return

    saved = 0
    skipped = 0
    async with async_session_maker() as db:
        for idx, item in enumerate(results, 1):
            logger.info(f"[{idx}/{len(results)}] Сохраняем {item.get('source_id', '?')}...")
            ok = await save_tender_to_db(db, item)
            if ok:
                saved += 1
            else:
                skipped += 1

    logger.info("=" * 60)
    logger.info(f"✅ Успешно сохранено в БД: {saved}")
    if skipped > 0:
        logger.info(f"⏭️ Пропущено (уже есть в БД): {skipped}")
    logger.info("=" * 60)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\n🛑 Парсинг прерван пользователем")
    except Exception as e:
        logger.critical(f"💥 КРИТИЧЕСКАЯ ОШИБКА: {e}")
        import traceback
        logger.critical(traceback.format_exc())