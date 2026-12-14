import logging
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.tender import File, Lot, Tender
from app.services.doc_extractor import extract_text_from_file

logger = logging.getLogger(__name__)


async def save_tender_to_db(db: AsyncSession, tender_data: dict) -> bool:
    try:
        stmt = select(Tender).where(
            Tender.source == str(tender_data["source"]),
            Tender.source_id == str(tender_data["source_id"]),
        )
        result = await db.execute(stmt)
        tender = result.scalar_one_or_none()

        fields = (
            "title", "amount", "source_url", "customer_name", "customer_unp",
            "customer_address", "customer_contact_person", "customer_contact_phone",
            "customer_contact_email", "tender_type", "industry", "financing_source",
            "delivery_address", "submission_end", "status",
        )

        if tender:
            for f in fields:
                val = tender_data.get(f)
                if val is not None and val != "":
                    setattr(tender, f, val)
        else:
            tender = Tender(
                source=str(tender_data["source"]),
                source_id=str(tender_data["source_id"]),
                title=tender_data.get("title", "Без названия"),
                amount=tender_data.get("amount", 0.0),
                source_url=tender_data.get("source_url", ""),
                customer_name=tender_data.get("customer_name"),
                customer_unp=tender_data.get("customer_unp"),
                customer_address=tender_data.get("customer_address"),
                customer_contact_person=tender_data.get("customer_contact_person"),
                customer_contact_phone=tender_data.get("customer_contact_phone"),
                customer_contact_email=tender_data.get("customer_contact_email"),
                tender_type=tender_data.get("tender_type"),
                industry=tender_data.get("industry"),
                financing_source=tender_data.get("financing_source"),
                delivery_address=tender_data.get("delivery_address"),
                submission_end=tender_data.get("submission_end"),
                status=str(tender_data.get("status", "active")),
                marker="none",
            )
            db.add(tender)
            await db.flush()

        lots = tender_data.get("lots") or []
        if lots:
            await db.execute(delete(Lot).where(Lot.tender_id == tender.id))
            for lot in lots:
                db.add(Lot(
                    tender_id=tender.id,
                    lot_number=lot.get("lot_number", 1),
                    title=lot.get("title", ""),
                    quantity=lot.get("quantity"),
                    okr_code=lot.get("okr_code"),
                    amount=lot.get("amount"),
                ))

        files = tender_data.get("files") or []
        if files:
            await db.execute(delete(File).where(File.tender_id == tender.id))
            for fl in files:
                fpath = fl.get("file_path", "")
                ftype = fl.get("file_type", "other")
                extracted = extract_text_from_file(fpath, ftype)
                db.add(File(
                    tender_id=tender.id,
                    filename=fl.get("filename", "document"),
                    file_path=fpath,
                    file_type=ftype,
                    status=fl.get("status", "ready"),
                    extracted_text=extracted if extracted else None,
                ))

        await db.commit()
        logger.info(f"Сохранена закупка {tender.source_id} (лотов: {len(lots)}, файлов: {len(files)})")
        return True

    except Exception as e:
        await db.rollback()
        logger.error(f"Ошибка сохранения {tender_data.get('source_id')}: {e}")
        return False