import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, EmailStr, Field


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

class User(BaseModel):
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

class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

class SetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)

class MakeAdminRequest(BaseModel):
    user_id: uuid.UUID

class ManagerCreate(BaseModel):
    name : str = Field(..., min_length=1, max_length=100)
    email : EmailStr
    password : str = Field(..., min_length=6, max_length=128)
    company_id : uuid.UUID
    company_role : CompanyRole = CompanyRole.editor  # editor: what every manager could do so far
