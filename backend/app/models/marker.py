from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Enum
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import enum
from app.core.database import Base


class MarkerStatus(str, enum.Enum):
    STUDYING = "studying"
    PREPARING_DOCS = "preparing_docs"
    DOCS_SUBMITTED = "docs_submitted"
    WON = "won"
    LOST = "lost"
    UNDER_CONTROL = "under_control"
    REQUEST_CLARIFICATION = "request_clarification"


class Marker(Base):
    __tablename__ = "markers"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tender_id = Column(Integer, ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False, index=True)
    
    status = Column(String(50), nullable=False)
    note = Column(Text, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship("User", back_populates="markers")
    tender = relationship("Tender", back_populates="markers")