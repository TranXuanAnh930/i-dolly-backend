import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, DateTime, Enum, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base_class import Base
from app.schema.identity.user import CompanyRole


class CompanyInvitation(Base):
    """An email invitation to join a company with a role (plans/rbac-redesign.md §3.7)."""

    __tablename__ = "company_invitations"
    __table_args__ = (
        CheckConstraint("accepted_at IS NULL OR revoked_at IS NULL", name="ck_company_invitations_one_outcome"),
        # One pending invitation per email per company.
        Index("uq_company_invitations_pending", "company_id", "email", unique=True,
              postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL")),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id = Column(UUID(as_uuid=True), ForeignKey("management_companies.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False)
    email = Column(String, nullable=False)  # lower-cased
    company_role = Column(Enum(CompanyRole, name="company_role_enum"), nullable=False)
    # SHA-256 of the token (app.utils.hashing.hash_token); the token itself is only in the email.
    token_hash = Column(String, unique=True, index=True, nullable=False)
    invited_by = Column(UUID(as_uuid=True), ForeignKey("users.id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    company = relationship("ManagementCompany")

    @property
    def is_pending(self) -> bool:
        return self.accepted_at is None and self.revoked_at is None

    @property
    def is_expired(self) -> bool:
        return self.expires_at <= datetime.now(timezone.utc)
