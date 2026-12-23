import uuid

from pydantic import Field

from app.schema.base import ApiModel


class ManagementCompanyBase(ApiModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(None, max_length=2000)
    contact_email: str | None = Field(None, max_length=200)

class ManagementCompanyCreate(ManagementCompanyBase):
    pass

class ManagementCompanyRead(ManagementCompanyBase):
    id: uuid.UUID
    is_active: bool = True  # false: deactivated, its managers are refused on every staff route

    model_config = {"from_attributes": True}
