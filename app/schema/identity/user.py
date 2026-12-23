import uuid
from datetime import datetime
from enum import Enum

from pydantic import EmailStr, Field

from app.schema.base import ApiModel


class UserRole(str, Enum):
    admin = "admin"
    manager = "manager"
    fan = "fan"


class CompanyRole(str, Enum):
    """What a manager may do inside their company (plans/rbac-redesign.md §3.1); stored in
    users.company_role, set exactly when users.company_id is."""
    owner = "owner"
    editor = "editor"
    viewer = "viewer"

class User(ApiModel):
    name : str = Field(..., min_length=1, max_length=100)
    email : EmailStr

class UserCreate(User):
    password : str = Field(..., min_length=6, max_length=128)

class UserOut(User):
    id : uuid.UUID
    role : UserRole
    company_id : uuid.UUID | None = None
    company_role : CompanyRole | None = None
    is_active : bool = True
    is_admin : bool = False
    is_verified : bool = False
    created_at : datetime
    updated_at : datetime

class CompanyMembership(ApiModel):
    """The manager's company and their role in it (plans/rbac-redesign.md §3.9)."""
    id : uuid.UUID
    name : str
    role : CompanyRole
    is_active : bool  # false: deactivated, so `permissions` is empty

class MeOut(UserOut):
    """GET /profile/me: the account, its company and what it may do. The frontend checks
    `permissions` (e.g. "buyer.read") instead of comparing role strings."""
    company : CompanyMembership | None = None
    permissions : list[str] = Field(default_factory=list)  # Permission values, in a fixed order

class ChangePasswordRequest(ApiModel):
    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)

class ForgotPasswordRequest(ApiModel):
    email: EmailStr

class SetPasswordRequest(ApiModel):
    token: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)

class MakeAdminRequest(ApiModel):
    user_id: uuid.UUID

class ManagerCreate(ApiModel):
    name : str = Field(..., min_length=1, max_length=100)
    email : EmailStr
    password : str = Field(..., min_length=6, max_length=128)
    company_id : uuid.UUID
    company_role : CompanyRole = CompanyRole.editor  # editor: what every manager could do so far

class AccessTokenRead(ApiModel):
    """Login. The refresh token is only ever sent as an httponly cookie."""
    access_token: str

class SessionRenewedRead(AccessTokenRead):
    """A new session for someone already signed in: a refresh, or a changed password."""
    msg: str
