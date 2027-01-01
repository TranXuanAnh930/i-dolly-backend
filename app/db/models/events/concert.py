import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base_class import Base
from app.schema.events.concert import ConcertStatus


class Concert(Base):

    __tablename__ = "concerts"

    id = Column(UUID(as_uuid=True), primary_key=True, index=True, default=uuid.uuid4)
    company_id = Column(UUID(as_uuid=True), ForeignKey("management_companies.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    venue_id = Column(UUID(as_uuid=True), ForeignKey("venues.id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    capacity = Column(Integer, nullable=False)  # may be below the venue's capacity; not DB-enforced
    event_datetime = Column(DateTime(timezone=True), nullable=False)
    doors_open_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(Enum(ConcertStatus, name="concert_status_enum"), nullable=False, server_default="scheduled")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), server_onupdate=func.now(), nullable=False)

    company = relationship("ManagementCompany", back_populates="concerts")
    venue = relationship("Venue", back_populates="concerts")
    performers = relationship("ConcertPerformer", back_populates="concert")
    ticket_types = relationship("TicketType", back_populates="concert")

    def is_open_for_sales(self, now: datetime | None = None) -> bool:
        """Whether a ticket may still be sold, drawn or paid for. Campaigns have their own windows
        and aren't touched when the concert is cancelled, so every sales path checks this too."""
        now = now or datetime.now(timezone.utc)
        return self.status not in (ConcertStatus.cancelled, ConcertStatus.completed) and self.event_datetime > now


class ConcertPerformer(Base):

    __tablename__ = "concert_performers"

    id = Column(UUID(as_uuid=True), primary_key=True, index=True, default=uuid.uuid4)
    concert_id = Column(UUID(as_uuid=True), ForeignKey("concerts.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False)
    idol_id = Column(UUID(as_uuid=True), ForeignKey("idols.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=True)
    group_id = Column(UUID(as_uuid=True), ForeignKey("groups.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=True)

    concert = relationship("Concert", back_populates="performers")
    idol = relationship("Idol")
    group = relationship("Group")
