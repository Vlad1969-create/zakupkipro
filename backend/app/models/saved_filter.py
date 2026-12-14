from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text, ForeignKey
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.core.database import Base


class SavedFilter(Base):
    __tablename__ = "saved_filters"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    preset_key = Column(String(64), nullable=True, index=True)
    name = Column(String(200), nullable=False)
    keywords = Column(Text, nullable=True)
    exclude_keywords = Column(Text, nullable=True)
    expert_mode = Column(Boolean, default=False)
    okr_codes = Column(Text, nullable=True)
    customer_unps = Column(Text, nullable=True)
    sources = Column(Text, nullable=True)
    industry = Column(String(200), nullable=True)
    region = Column(String(200), nullable=True)
    tender_types = Column(Text, nullable=True)
    statuses = Column(Text, nullable=True)
    financing_sources = Column(Text, nullable=True)
    min_amount = Column(Float, nullable=True)
    max_amount = Column(Float, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    user = relationship("User", back_populates="filters")