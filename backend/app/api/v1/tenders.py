import os
import sys
import subprocess
import json
import logging
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse as FastAPIFileResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.database import get_db
from app.models.saved_filter import SavedFilter
from app.models.tender import File, Lot, Tender
from app.schemas.tender import TenderListResponse, TenderResponse
from app.services.doc_extractor import extract_text_from_file
from app.services.filter_engine import build_filter_conditions

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tenders", tags=["tenders"])


class TenderActionUpdate(BaseModel):
    is_favorite: Optional[bool] = None
    is_hidden: Optional[bool] = None
    marker: Optional[str] = None
    comment: Optional[str] = None


class BulkTenderAction(BaseModel):
    ids: List[int]
    action: str
    marker: Optional[str] = None


@router.post("/sync")
async def sync_tenders_from_sites(
    filter_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Запускает парсинг через subprocess (обход NotImplementedError на Windows)."""
    if filter_id is None:
        return {"ok": False, "error": "Не указан filter_id"}
    
    import os
    import sys
    import subprocess
    import json
    
    backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    script_path = os.path.join(backend_dir, "run_scraper.py")
    
    try:
        logger.info(f"🚀 Запуск парсинга для фильтра #{filter_id} через subprocess...")
        result = subprocess.run(
            [sys.executable, script_path, "--filter_id", str(filter_id)],
            cwd=backend_dir,
            capture_output=True,
            text=True,
            timeout=600,
        )
        
        if result.returncode == 0:
            for line in result.stdout.strip().split("\n"):
                if line.startswith("{"):
                    try:
                        return json.loads(line)
                    except:
                        pass
            return {"ok": True, "message": "Парсинг завершён"}
        else:
            logger.error(f"❌ Ошибка парсинга: {result.stderr[-500:]}")
            return {"ok": False, "error": result.stderr[-500:]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Превышено время (10 мин)"}
    except Exception as e:
        logger.error(f"❌ Ошибка запуска: {e}")
        return {"ok": False, "error": str(e)}

    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Превышено время (10 мин)"}
    except Exception as e:
        logger.error(f"❌ Ошибка запуска: {e}")
        return {"ok": False, "error": str(e)}


@router.post("/bulk")
async def bulk_update_tenders(
    payload: BulkTenderAction,
    db: AsyncSession = Depends(get_db),
):
    if not payload.ids:
        return {"ok": True, "affected": 0}
    ids = list(set(payload.ids))
    act = payload.action
    if act == "favorite":
        await db.execute(update(Tender).where(Tender.id.in_(ids)).values(is_favorite=True, is_hidden=False))
    elif act == "unfavorite":
        await db.execute(update(Tender).where(Tender.id.in_(ids)).values(is_favorite=False))
    elif act == "hide":
        await db.execute(update(Tender).where(Tender.id.in_(ids)).values(is_hidden=True))
    elif act == "unhide":
        await db.execute(update(Tender).where(Tender.id.in_(ids)).values(is_hidden=False))
    elif act == "marker":
        val = payload.marker or "none"
        vals = {"marker": val}
        if val != "none":
            vals["is_favorite"] = True
        await db.execute(update(Tender).where(Tender.id.in_(ids)).values(**vals))
    elif act == "delete":
        await db.execute(delete(Lot).where(Lot.tender_id.in_(ids)))
        await db.execute(delete(File).where(File.tender_id.in_(ids)))
        await db.execute(delete(Tender).where(Tender.id.in_(ids)))
    else:
        raise HTTPException(status_code=400, detail="Неизвестное действие")
    await db.commit()
    return {"ok": True, "affected": len(ids)}


@router.get("/", response_model=TenderListResponse)
async def get_tenders(
    page: int = Query(1, ge=1),
    per_page: int = Query(100, ge=1, le=200),
    filter_id: Optional[int] = None,
    search: Optional[str] = None,
    sort_by: str = Query("scraped_at"),
    tab: str = Query("all"),
    marker: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    conditions = []

    if tab == "saved":
        conditions.append((Tender.is_favorite == True) & (Tender.is_hidden == False))
    elif tab == "hidden":
        conditions.append(Tender.is_hidden == True)
    else:
        conditions.append(Tender.is_hidden == False)

    if marker:
        conditions.append(Tender.marker == marker)

    if filter_id:
        f_res = await db.execute(select(SavedFilter).where(SavedFilter.id == filter_id))
        sf = f_res.scalar_one_or_none()
        if sf:
            conditions.extend(
                build_filter_conditions(
                    keywords=sf.keywords,
                    exclude_keywords=sf.exclude_keywords,
                    expert_mode=bool(sf.expert_mode),
                    okr_codes=sf.okr_codes,
                    customer_unps=sf.customer_unps,
                    sources=sf.sources,
                    industry=sf.industry,
                    region=sf.region,
                    min_amount=sf.min_amount,
                    max_amount=sf.max_amount,
                    statuses=sf.statuses,
                    tender_types=sf.tender_types,
                    financing_sources=sf.financing_sources,
                )
            )

    if search and search.strip():
        conditions.extend(build_filter_conditions(keywords=search.strip(), expert_mode=True))

    where_clause = and_(*conditions) if conditions else True

    total_result = await db.execute(select(func.count(Tender.id)).where(where_clause))
    total = total_result.scalar() or 0

    if sort_by == "submission_end":
        order_col = Tender.submission_end.asc().nullslast()
    elif sort_by == "amount":
        order_col = Tender.amount.desc().nullslast()
    else:
        order_col = Tender.scraped_at.desc()

    offset = (page - 1) * per_page
    query = (
        select(Tender)
        .options(selectinload(Tender.lots), selectinload(Tender.files))
        .where(where_clause)
        .offset(offset)
        .limit(per_page)
        .order_by(order_col)
    )
    result = await db.execute(query)
    tenders = result.scalars().all()

    return TenderListResponse(items=tenders, total=total, page=page, per_page=per_page)


@router.get("/files/{file_id}/text")
async def get_file_text(file_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(File).where(File.id == file_id))
    db_file = result.scalar_one_or_none()
    if not db_file:
        raise HTTPException(status_code=404, detail="Файл не найден")
    if not db_file.extracted_text:
        txt = extract_text_from_file(db_file.file_path, db_file.file_type)
        if txt:
            db_file.extracted_text = txt
            await db.commit()
    return {
        "id": db_file.id,
        "filename": db_file.filename,
        "file_type": db_file.file_type,
        "text": db_file.extracted_text or "Текст не удалось извлечь.",
    }


@router.get("/files/{file_id}/download")
async def download_tender_file(file_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(File).where(File.id == file_id))
    db_file = result.scalar_one_or_none()
    if not db_file:
        raise HTTPException(status_code=404, detail="Файл не найден")
    if db_file.file_path.startswith("http"):
        return RedirectResponse(url=db_file.file_path)
    path = Path(db_file.file_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Файл отсутствует на диске")
    return FastAPIFileResponse(path=str(path), filename=path.name)


@router.patch("/{tender_id}", response_model=TenderResponse)
async def update_tender_actions(
    tender_id: int,
    payload: TenderActionUpdate,
    db: AsyncSession = Depends(get_db),
):
    query = (
        select(Tender)
        .options(selectinload(Tender.lots), selectinload(Tender.files))
        .where(Tender.id == tender_id)
    )
    result = await db.execute(query)
    tender = result.scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Закупка не найдена")
    if payload.is_favorite is not None:
        tender.is_favorite = payload.is_favorite
    if payload.is_hidden is not None:
        tender.is_hidden = payload.is_hidden
    if payload.marker is not None:
        tender.marker = payload.marker
    if payload.comment is not None:
        tender.comment = payload.comment
    await db.commit()
    await db.refresh(tender)
    return tender