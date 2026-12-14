from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel


class LotResponse(BaseModel):
    id: int
    lot_number: int
    title: str
    quantity: Optional[str] = None
    okr_code: Optional[str] = None
    amount: Optional[float] = None

    class Config:
        from_attributes = True


class FileResponse(BaseModel):
    id: int
    filename: str
    file_path: str
    file_type: str
    status: str
    extracted_text: Optional[str] = None

    class Config:
        from_attributes = True


class TenderResponse(BaseModel):
    id: int
    source: str
    source_id: str
    source_url: Optional[str] = None
    title: str
    description: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = "BYN"
    status: Optional[str] = None
    tender_type: Optional[str] = None
    industry: Optional[str] = None
    financing_source: Optional[str] = None
    delivery_address: Optional[str] = None
    customer_name: Optional[str] = None
    customer_unp: Optional[str] = None
    customer_address: Optional[str] = None
    customer_contact_person: Optional[str] = None
    customer_contact_phone: Optional[str] = None
    customer_contact_email: Optional[str] = None
    published_at: Optional[datetime] = None
    submission_start: Optional[datetime] = None
    submission_end: Optional[datetime] = None
    scraped_at: Optional[datetime] = None
    is_favorite: bool = False
    is_hidden: bool = False
    marker: Optional[str] = "none"
    comment: Optional[str] = None
    lots: List[LotResponse] = list()
    files: List[FileResponse] = list()

    class Config:
        from_attributes = True


class TenderListResponse(BaseModel):
    items: List[TenderResponse]
    total: int
    page: int
    per_page: int
