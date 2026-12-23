import uuid

from pydantic import Field

from app.schema.base import ApiModel


class PositionBase(ApiModel):
    name: str = Field(..., min_length=1, max_length=100)

class PositionCreate(PositionBase):
    pass

class PositionRead(PositionBase):
    id: uuid.UUID

    model_config = {"from_attributes": True}

class IdolPositionAssign(ApiModel):
    idol_id: uuid.UUID
    position_id: uuid.UUID
    is_primary: bool = False

class IdolPositionRead(ApiModel):
    idol_id: uuid.UUID
    position_id: uuid.UUID
    is_primary: bool
    position: PositionRead

    model_config = {"from_attributes": True}
