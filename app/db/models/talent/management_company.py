import uuid

from sqlalchemy import Boolean, Column, DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base_class import Base


class ManagementCompany(Base):

    __tablename__ = "management_companies"

    id = Column(UUID(as_uuid=True), primary_key=True, index=True, default=uuid.uuid4)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    contact_email = Column(String, nullable=True)
    is_active = Column(Boolean, server_default=func.true(), nullable=False)  # false: its staff are refused
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # passive_deletes="all": staff and concerts are ON DELETE RESTRICT, so a delete with either left
    # fails in Postgres instead of SQLAlchemy first nulling their company_id.
    staff = relationship("Users", back_populates="company", passive_deletes="all")
    groups = relationship("Group", back_populates="company")
    idols = relationship("Idol", back_populates="company")
    concerts = relationship("Concert", back_populates="company", passive_deletes="all")
