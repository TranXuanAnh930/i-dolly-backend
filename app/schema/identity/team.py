"""Company teams: invitations, members and the admin user list (plans/rbac-redesign.md §3.7, phase 3)."""

import uuid
from datetime import datetime
from enum import Enum

from pydantic import EmailStr, Field, model_validator

from app.schema.base import ApiModel
from app.schema.identity.user import CompanyRole, UserOut


class InvitationCreate(ApiModel):
    email: EmailStr
    company_role: CompanyRole


class InvitationRead(ApiModel):
    id: uuid.UUID
    company_id: uuid.UUID
    email: str
    company_role: CompanyRole
    invited_by: uuid.UUID | None
    expires_at: datetime
    is_expired: bool  # still listed until resent or revoked
    created_at: datetime

    model_config = {"from_attributes": True}


class InvitationPreview(ApiModel):
    """What the accept page shows before the invitee picks a name and password."""
    company_name: str
    email: str
    company_role: CompanyRole
    expires_at: datetime


class InvitationAccept(ApiModel):
    token: str = Field(..., min_length=1, max_length=200)
    name: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=6, max_length=128)


class MemberRead(ApiModel):
    id: uuid.UUID
    name: str
    email: str
    company_role: CompanyRole
    is_active: bool  # removed members stay listed, deactivated
    created_at: datetime

    model_config = {"from_attributes": True}


class MemberUpdate(ApiModel):
    company_role: CompanyRole


class AccountType(str, Enum):
    """Account types an admin can switch a user to; a manager account only comes from an invitation."""
    admin = "admin"
    fan = "fan"


class AdminUserUpdate(ApiModel):
    """Fields left out (or null) are unchanged. `role` takes the user off their company, so it
    can't be combined with `company_role`."""
    is_active: bool | None = None
    role: AccountType | None = None
    company_role: CompanyRole | None = None

    @model_validator(mode="after")
    def _one_change_at_least(self) -> "AdminUserUpdate":
        if self.is_active is None and self.role is None and self.company_role is None:
            raise ValueError("Give at least one of is_active, role, company_role")
        if self.role is not None and self.company_role is not None:
            raise ValueError("role and company_role can't be changed together")
        return self


class AdminUsersPage(ApiModel):
    page: int
    limit: int
    count: int
    data: list[UserOut]
