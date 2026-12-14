from sqlalchemy import Column, Integer, String, Text, DateTime, Float, Boolean, ForeignKey
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import enum
from app.core.database import Base


class TenderSource(str, enum.Enum):
    GOSZAKUPKI = "goszakupki.by"
    ICETRADE = "icetrade.by"
    BUTB = "butb.by"
    PPT_BUTB = "ppt.butb.by"
    MTS = "mts.by"


class TenderStatus(str, enum.Enum):
    ACTIVE = "active"
    SUBMISSION = "submission"
    EXAMINATION = "examination"
    BARGAIN = "bargain"
    QUANTIFICATION = "quantification"
    SIGNING = "signing"
    CLOSED = "closed"


class MarkerStatus(str, enum.Enum):
    NONE = "none"
    STUDYING = "studying"
    REQUEST_CLARIFICATION = "request_clarification"
    PREPARING_DOCS = "preparing_docs"
    DOCS_SUBMITTED = "docs_submitted"
    WON = "won"
    LOST = "lost"
    UNDER_CONTROL = "under_control"


class Tender(Base):
    __tablename__ = "tenders"

    id = Column(Integer, primary_key=True, index=True)
    source = Column(String(50), nullable=False, index=True)
    source_id = Column(String(100), nullable=False, index=True)
    source_url = Column(String(1000), nullable=True)
    
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    
    customer_name = Column(String(500), nullable=True)
    customer_unp = Column(String(20), nullable=True)
    customer_address = Column(String(500), nullable=True)
    customer_contact_person = Column(String(200), nullable=True)
    customer_contact_phone = Column(String(50), nullable=True)
    customer_contact_email = Column(String(200), nullable=True)
    
    tender_type = Column(String(200), nullable=True)
    status = Column(String(50), default="active")
    marker = Column(String(50), default="none")
    
    amount = Column(Float, nullable=True)
    currency = Column(String(10), default="BYN")
    
    industry = Column(String(200), nullable=True)
    okr_codes = Column(Text, nullable=True)
    
    region = Column(String(200), nullable=True)
    delivery_address = Column(String(500), nullable=True)
    financing_source = Column(String(200), nullable=True)
    
    submission_start = Column(DateTime(timezone=True), nullable=True)
    submission_end = Column(DateTime(timezone=True), nullable=True)
    delivery_start = Column(DateTime(timezone=True), nullable=True)
    delivery_end = Column(DateTime(timezone=True), nullable=True)
    
    winner_name = Column(String(500), nullable=True)
    winner_unp = Column(String(20), nullable=True)
    winner_amount = Column(Float, nullable=True)
    
    is_favorite = Column(Boolean, default=False)
    is_hidden = Column(Boolean, default=False)
    comment = Column(Text, nullable=True)
    
    scraped_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    lots = relationship("Lot", back_populates="tender", cascade="all, delete-orphan")
    files = relationship("File", back_populates="tender", cascade="all, delete-orphan")
    documents = relationship("Document", back_populates="tender", cascade="all, delete-orphan")
    comments = relationship("Comment", back_populates="tender", cascade="all, delete-orphan")
    markers = relationship("Marker", back_populates="tender", cascade="all, delete-orphan")
    hidden_by = relationship("HiddenTender", back_populates="tender", cascade="all, delete-orphan")


class Lot(Base):
    __tablename__ = "lots"
    
    id = Column(Integer, primary_key=True, index=True)
    tender_id = Column(Integer, ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False, index=True)
    lot_number = Column(Integer, nullable=False)
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    quantity = Column(String(500), nullable=True)
    unit = Column(String(50), nullable=True)
    okr_code = Column(String(50), nullable=True)
    amount = Column(Float, nullable=True)
    delivery_start = Column(DateTime(timezone=True), nullable=True)
    delivery_end = Column(DateTime(timezone=True), nullable=True)
    delivery_address = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    tender = relationship("Tender", back_populates="lots")


class File(Base):
    __tablename__ = "files"
    
    id = Column(Integer, primary_key=True, index=True)
    tender_id = Column(Integer, ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(500), nullable=False)
    file_path = Column(String(1000), nullable=False)
    file_type = Column(String(10), nullable=False)
    file_size = Column(Integer, nullable=True)
    status = Column(String(50), default="ready")
    extracted_text = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    tender = relationship("Tender", back_populates="files")