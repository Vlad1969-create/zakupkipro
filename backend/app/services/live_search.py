import asyncio
import logging
import re
from typing import Any, Dict, Optional
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.saved_filter import SavedFilter
from app.models.tender import File, Lot, Tender
from app.services.doc_extractor import extract_text_from_file
from app.services.filter_engine import _split_phrases, _stem_word
from scrapers.goszakupki import GoszakupkiScraper

logger = logging.getLogger(__name__)

DELAY_BETWEEN_SOURCES = 15.0


def _matches_exclude(item: Dict[str, Any], exclude_raw: Optional[str]) -> bool:
    phrases = _split_phrases(exclude_raw)
    if not phrases:
        return False
    haystack = " ".join([
        str(item.get("title") or ""),
        str(item.get("customer_name") or ""),
        " ".join(str(l.get("title") or "") for l in (item.get("lots") or [])),
    ]).lower()
    for ph in phrases:
        words = [w for w in re.findall(r"[а-яА-ЯёЁa-zA-Z0-9-]+", ph) if len(w) >= 2]
        if words and all(_stem_word(w) in haystack for w in words):
            return True
    return False


async def run_live_scrape_for_filter(db: AsyncSession, sf: SavedFilter, pages_per_query: int = 1) -> Dict[str, int]:
    allowed = [s.strip() for s in re.split(r"[,;\s]+", sf.sources or "") if s.strip()]
    total_fetched = 0
    total_saved = 0

    kw_list = _split_phrases(sf.keywords)
    okr_list = [c.strip() for c in re.split(r"[,;\s]+", sf.okr_codes or "") if c.strip()]
    unp_list = [u.strip() for u in re.split(r"[,;\s]+", sf.customer_unps or "") if u.strip()]
    types_list = [t.strip() for t in re.split(r"[,;]+", sf.tender_types or "") if t.strip()]
    statuses_list = [s.strip() for s in re.split(r"[,;]+", sf.statuses or "") if s.strip()]
    fin_list = [f.strip() for f in re.split(r"[,;]+", sf.financing_sources or "") if f.strip()]

    # goszakupki.by
    if not allowed or "goszakupki.by" in allowed:
        logger.info("🌐 goszakupki.by...")
        gos = GoszakupkiScraper(
            keywords=kw_list, okr_codes=okr_list, customer_unps=unp_list,
            region=sf.region, industry=sf.industry, tender_types=types_list,
            statuses=statuses_list, financing_sources=fin_list,
            min_amount=sf.min_amount, max_amount=sf.max_amount,
            pages_per_query=pages_per_query, download_files=True,
        )
        raw = await gos.run()
        total_fetched += len(raw)
        for item in raw:
            if _matches_exclude(item, sf.exclude_keywords):
                continue
            if await _save_item(db, item):
                total_saved += 1

    return {"fetched": total_fetched, "saved": total_saved}


async def _save_item(db: AsyncSession, item: Dict[str, Any]) -> bool:
    try:
        exists_q = await db.execute(select(Tender.id).where(
            and_(Tender.source == item["source"], Tender.source_id == item["source_id"])
        ))
        if exists_q.scalar_one_or_none() is not None:
            return False
        tender_obj = Tender(
            source=item["source"], source_id=item["source_id"],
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
                tender_id=tender_obj.id, lot_number=ld.get("lot_number") or 1,
                title=ld.get("title") or "", quantity=ld.get("quantity"),
                okr_code=ld.get("okr_code"), amount=ld.get("amount") or 0.0,
            ))
        for fd in item.get("files") or []:
            fpath = fd.get("file_path") or ""
            ftype = fd.get("file_type") or "file"
            extracted = None
            if fpath and not fpath.startswith("http"):
                try:
                    extracted = extract_text_from_file(fpath, ftype)
                except Exception:
                    extracted = None
            db.add(File(
                tender_id=tender_obj.id, filename=fd.get("filename") or "document",
                file_path=fpath, file_type=ftype, extracted_text=extracted,
            ))
        await db.commit()
        return True
    except Exception as e:
        await db.rollback()
        logger.error(f"❌ Ошибка сохранения {item.get('source_id')}: {e}")
        return False


async def run_live_scrape_all_active(db: AsyncSession) -> Dict[str, int]:
    res = await db.execute(
        select(SavedFilter).where(SavedFilter.is_active == True).order_by(SavedFilter.id.asc())
    )
    filters = res.scalars().all()
    tf = ts = 0
    for idx, sf in enumerate(filters, 1):
        logger.info(f"🔍 Фильтр {idx}/{len(filters)}: {sf.name}")
        st = await run_live_scrape_for_filter(db, sf, pages_per_query=1)
        tf += st["fetched"]
        ts += st["saved"]
        if idx < len(filters):
            await asyncio.sleep(10)
    return {"filters_processed": len(filters), "fetched": tf, "saved": ts}