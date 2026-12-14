from sqlalchemy import Column, Integer, DateTime, ForeignKey
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.core.database import Base


class HiddenTender(Base):
    __tablename__ = "hidden_tenders"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tender_id = Column(Integer, ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False, index=True)
    
    hidden_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="hidden_tenders")
    tender = relationship("Tender", back_populates="hidden_by")