import sys
import os
import asyncio
import json
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from scrapers.goszakupki import GoszakupkiScraper
from app.core.database import async_session_maker
from app.models.saved_filter import SavedFilter
from app.models.tender import Tender, Lot, File
from app.services.filter_engine import _split_phrases
from sqlalchemy import select, and_

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


async def save_tender(db, item):
    try:
        exists_q = await db.execute(
            select(Tender.id).where(
                and_(Tender.source == item["source"], Tender.source_id == item["source_id"])
            )
        )
        if exists_q.scalar_one_or_none() is not None:
            return False
        
        tender_obj = Tender(
            source=item["source"],
            source_id=item["source_id"],
            source_url=item.get("source_url"),
            title=item.get("title") or "Без названия",
            customer_name=item.get("customer_name"),
            customer_unp=item.get("customer_unp"),
            customer_address=item.get("customer_address"),
            customer_contact_person=item.get("customer_contact_person"),
            customer_contact_phone=item.get("customer_contact_phone"),
            customer_contact_email=item.get("customer_contact_email"),
            tender_type=item.get("tender_type"),
            status=item.get("status") or "active",
            submission_end=item.get("submission_end"),
            amount=item.get("amount") or 0.0,
            currency=item.get("currency") or "BYN",
            financing_source=item.get("financing_source"),
            industry=item.get("industry"),
            delivery_address=item.get("delivery_address"),
        )
        db.add(tender_obj)
        await db.flush()
        
        for ld in item.get("lots") or []:
            db.add(Lot(
                tender_id=tender_obj.id,
                lot_number=ld.get("lot_number") or 1,
                title=ld.get("title") or "",
                quantity=ld.get("quantity"),
                okr_code=ld.get("okr_code"),
                amount=ld.get("amount") or 0.0,
            ))
        
        for fd in item.get("files") or []:
            db.add(File(
                tender_id=tender_obj.id,
                filename=fd.get("filename") or "document",
                file_path=fd.get("file_path") or "",
                file_type=fd.get("file_type") or "file",
            ))
        
        await db.commit()
        return True
    except Exception as e:
        await db.rollback()
        logger.error(f"❌ Ошибка сохранения {item.get('source_id')}: {e}")
        return False


async def main():
    filter_id = None
    for i, arg in enumerate(sys.argv):
        if arg == "--filter_id" and i + 1 < len(sys.argv):
            filter_id = int(sys.argv[i + 1])
    
    if filter_id is None:
        logger.error("❌ Не указан --filter_id")
        sys.exit(1)
    
    logger.info(f"🚀 Запуск парсинга для фильтра #{filter_id}")
    
    async with async_session_maker() as db:
        res = await db.execute(select(SavedFilter).where(SavedFilter.id == filter_id))
        sf = res.scalar_one_or_none()
        
        if not sf:
            logger.error(f"❌ Фильтр #{filter_id} не найден")
            sys.exit(1)
        
        logger.info(f"📋 Фильтр: {sf.name}")
        logger.info(f"   Ключевые слова: {sf.keywords}")
        
        kw_list = _split_phrases(sf.keywords) if sf.keywords else []
        region = sf.region
        statuses_list = [s.strip() for s in (sf.statuses or "").split(",") if s.strip()] if sf.statuses else []
        
        if not kw_list:
            logger.warning("⚠️ Нет ключевых слов в фильтре")
            sys.exit(1)
        
        scraper = GoszakupkiScraper(
            keywords=kw_list,
            region=region,
            statuses=statuses_list,
            pages_per_query=2,
            download_files=True,
        )
        
        results = await scraper.run()
        logger.info(f"📊 Найдено закупок: {len(results)}")
        
        saved = 0
        skipped = 0
        for idx, item in enumerate(results, 1):
            logger.info(f"[{idx}/{len(results)}] Сохраняем {item.get('source_id', '?')}...")
            ok = await save_tender(db, item)
            if ok:
                saved += 1
            else:
                skipped += 1
        
        logger.info(f"✅ Сохранено: {saved}, пропущено: {skipped}")
        
        result = {"ok": True, "fetched": len(results), "saved": saved, "skipped": skipped}
        print(json.dumps(result))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\n🛑 Прервано")
    except Exception as e:
        logger.critical(f"💥 Ошибка: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)