import os
import sys
import subprocess
import json
import logging
from typing import Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.models.saved_filter import SavedFilter
from app.models.tender import Tender
from app.services.filter_engine import _split_phrases, build_filter_conditions

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/filters", tags=["filters"])

COMMON_EXCLUDE = (
    "оптоволокно, волс, оптический кабель, телефонный, интернет, домофон, "
    "пожарная сигнализация, видеонаблюдение, лифтовой, медицинское оборудование, "
    "бытовой техники, вакансия, обучение, курсы"
)

DEFAULT_PRESETS = [
    {
        "preset_key": "electrohoz",
        "name": "1. Ответственный за электрохозяйство",
        "keywords": "ответственный за электрохозяйство, ответственный за эл.хоз, эксплуатация электрохозяйства",
        "exclude_keywords": COMMON_EXCLUDE,
        "expert_mode": True,
        "okr_codes": None, "industry": None, "region": None,
        "tender_types": None, "statuses": "Submission,SubmissionEss",
        "financing_sources": None, "min_amount": None, "max_amount": None, "sources": None,
    },
    {
        "preset_key": "eu_ktp_service",
        "name": "2. Обслуживание электроустановок и ТП/КТП",
        "keywords": "обслуживание электроустановок, техническое обслуживание электроустановок, обслуживание трансформаторной подстанции, обслуживание тп, обслуживание ктп",
        "exclude_keywords": COMMON_EXCLUDE + ", лифт",
        "expert_mode": True,
        "okr_codes": None, "industry": None, "region": None,
        "tender_types": None, "statuses": "Submission,SubmissionEss",
        "financing_sources": None, "min_amount": None, "max_amount": None, "sources": None,
    },
    {
        "preset_key": "ozp_teplo",
        "name": "3. Подготовка к ОЗП и теплохозяйство",
        "keywords": "подготовка к озп, подготовка к осенне-зимнему периоду, ответственный за теплохозяйство",
        "exclude_keywords": COMMON_EXCLUDE,
        "expert_mode": True,
        "okr_codes": None, "industry": None, "region": None,
        "tender_types": None, "statuses": "Submission,SubmissionEss",
        "financing_sources": None, "min_amount": None, "max_amount": None, "sources": None,
    },
    {
        "preset_key": "electromontazh",
        "name": "4. Электромонтажные работы",
        "keywords": "электромонтажные работы, монтаж кабельных линий, прокладка кабеля, монтаж электрооборудования",
        "exclude_keywords": COMMON_EXCLUDE,
        "expert_mode": True,
        "okr_codes": None, "industry": None, "region": None,
        "tender_types": None, "statuses": "Submission,SubmissionEss",
        "financing_sources": None, "min_amount": None, "max_amount": None, "sources": None,
    },
    {
        "preset_key": "cable_repair_muff",
        "name": "5. Ремонт КЛ, поиск повреждений и муфты",
        "keywords": "ремонт кабельной линии, ремонт кабельных линий, поиск повреждения кабеля, отыскание места повреждения, монтаж соединительной муфты",
        "exclude_keywords": COMMON_EXCLUDE,
        "expert_mode": True,
        "okr_codes": None, "industry": None, "region": None,
        "tender_types": None, "statuses": "Submission,SubmissionEss",
        "financing_sources": None, "min_amount": None, "max_amount": None, "sources": None,
    },
]


class FilterPayload(BaseModel):
    preset_key: Optional[str] = None
    name: str = "Новый фильтр"
    keywords: Optional[str] = None
    exclude_keywords: Optional[str] = None
    expert_mode: bool = False
    okr_codes: Optional[str] = None
    customer_unps: Optional[str] = None
    sources: Optional[str] = None
    industry: Optional[str] = None
    region: Optional[str] = None
    tender_types: Optional[str] = None
    statuses: Optional[str] = None
    financing_sources: Optional[str] = None
    min_amount: Optional[float] = None
    max_amount: Optional[float] = None
    is_active: bool = True


class FilterResponse(FilterPayload):
    id: int
    match_count: int = 0

    class Config:
        from_attributes = True


def _to_payload(f: SavedFilter) -> FilterPayload:
    return FilterPayload(
        preset_key=f.preset_key, name=f.name,
        keywords=f.keywords, exclude_keywords=f.exclude_keywords,
        expert_mode=bool(f.expert_mode), okr_codes=f.okr_codes,
        customer_unps=f.customer_unps, sources=f.sources,
        industry=f.industry, region=f.region,
        tender_types=f.tender_types, statuses=f.statuses,
        financing_sources=f.financing_sources,
        min_amount=f.min_amount, max_amount=f.max_amount,
        is_active=bool(f.is_active),
    )


async def _count_matches(db: AsyncSession, data: FilterPayload) -> int:
    conds = build_filter_conditions(
        keywords=data.keywords, exclude_keywords=data.exclude_keywords,
        expert_mode=data.expert_mode, okr_codes=data.okr_codes,
        customer_unps=data.customer_unps, sources=data.sources,
        industry=data.industry, region=data.region,
        min_amount=data.min_amount, max_amount=data.max_amount,
        statuses=data.statuses, tender_types=data.tender_types,
        financing_sources=data.financing_sources,
    )
    conds.append(Tender.is_hidden == False)
    res = await db.execute(select(func.count(Tender.id)).where(and_(*conds)))
    return res.scalar() or 0


async def _run_scraper_async(filter_id: int):
    """Запускает парсинг в фоне через subprocess."""
    backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    script_path = os.path.join(backend_dir, "run_scraper.py")
    
    try:
        logger.info(f"🚀 Автозапуск парсинга для фильтра #{filter_id}...")
        subprocess.Popen(
            [sys.executable, script_path, "--filter_id", str(filter_id)],
            cwd=backend_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        logger.info(f"✅ Парсинг запущен в фоне для фильтра #{filter_id}")
    except Exception as e:
        logger.error(f"❌ Ошибка запуска парсинга: {e}")


async def ensure_default_presets(db: AsyncSession) -> None:
    res = await db.execute(select(SavedFilter.preset_key))
    existing_keys = {r[0] for r in res.all() if r[0]}
    created = False
    for p in DEFAULT_PRESETS:
        if p["preset_key"] not in existing_keys:
            db.add(SavedFilter(**p, is_active=True))
            created = True
    if created:
        await db.commit()


@router.get("/", response_model=List[FilterResponse])
async def list_filters(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(SavedFilter).order_by(SavedFilter.id.asc()))
    rows = res.scalars().all()
    if not rows:
        await ensure_default_presets(db)
        res = await db.execute(select(SavedFilter).order_by(SavedFilter.id.asc()))
        rows = res.scalars().all()
    out = []
    for f in rows:
        payload = _to_payload(f)
        cnt = await _count_matches(db, payload)
        out.append(FilterResponse(id=f.id, match_count=cnt, **payload.model_dump()))
    return out


@router.post("/restore-defaults", response_model=List[FilterResponse])
async def restore_all_defaults(db: AsyncSession = Depends(get_db)):
    await ensure_default_presets(db)
    return await list_filters(db)


@router.post("/{filter_id}/reset", response_model=FilterResponse)
async def reset_filter_to_preset(filter_id: int, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(SavedFilter).where(SavedFilter.id == filter_id))
    obj = res.scalar_one_or_none()
    if not obj:
        raise HTTPException(status_code=404, detail="Фильтр не найден")
    preset = next((p for p in DEFAULT_PRESETS if p["preset_key"] == obj.preset_key), None)
    if not preset:
        raise HTTPException(status_code=400, detail="Нет эталонного шаблона")
    for k, v in preset.items():
        setattr(obj, k, v)
    obj.customer_unps = None
    await db.commit()
    await db.refresh(obj)
    payload = _to_payload(obj)
    cnt = await _count_matches(db, payload)
    
    # Автозапуск парсинга
    await _run_scraper_async(obj.id)
    
    return FilterResponse(id=obj.id, match_count=cnt, **payload.model_dump())


@router.post("/preview-count")
async def preview_filter_count(payload: FilterPayload, db: AsyncSession = Depends(get_db)):
    total = await _count_matches(db, payload)
    word_counts = []
    for phrase in _split_phrases(payload.keywords):
        single = payload.model_copy(update={"keywords": phrase})
        c = await _count_matches(db, single)
        word_counts.append({"word": phrase, "count": c})
    return {"count": total, "word_counts": word_counts}


@router.post("/", response_model=FilterResponse)
async def create_filter(payload: FilterPayload, db: AsyncSession = Depends(get_db)):
    obj = SavedFilter(**payload.model_dump())
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    cnt = await _count_matches(db, payload)
    
    # Автозапуск парсинга после создания
    await _run_scraper_async(obj.id)
    
    return FilterResponse(id=obj.id, match_count=cnt, **payload.model_dump())


@router.patch("/{filter_id}", response_model=FilterResponse)
async def update_filter(filter_id: int, payload: FilterPayload, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(SavedFilter).where(SavedFilter.id == filter_id))
    obj = res.scalar_one_or_none()
    if not obj:
        raise HTTPException(status_code=404, detail="Фильтр не найден")
    data = payload.model_dump(exclude={"preset_key"})
    for k, v in data.items():
        setattr(obj, k, v)
    await db.commit()
    await db.refresh(obj)
    out_payload = FilterPayload(preset_key=obj.preset_key, **data)
    cnt = await _count_matches(db, out_payload)
    
    # Автозапуск парсинга после обновления
    await _run_scraper_async(obj.id)
    
    return FilterResponse(id=obj.id, match_count=cnt, **out_payload.model_dump())


@router.delete("/{filter_id}")
async def delete_filter(filter_id: int, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(SavedFilter).where(SavedFilter.id == filter_id))
    obj = res.scalar_one_or_none()
    if not obj:
        raise HTTPException(status_code=404, detail="Фильтр не найден")
    await db.delete(obj)
    await db.commit()
    return {"ok": True}