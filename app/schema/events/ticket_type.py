import uuid
from datetime import datetime
from enum import Enum

from pydantic import Field

from app.schema.base import ApiModel
from app.utils.tax import MAX_PRICE_YEN


class TicketTier(str, Enum):
    vip = "vip"
    premium = "premium"
    regular = "regular"

class SaleMethod(str, Enum):
    lottery = "lottery"
    direct = "direct"

class TicketTypeBase(ApiModel):
    tier: TicketTier
    price: int = Field(..., ge=0, le=MAX_PRICE_YEN)  # yen, tax-exclusive
    total_quantity: int = Field(..., ge=0)
    sale_method: SaleMethod = SaleMethod.lottery

class TicketTypeCreate(TicketTypeBase):
    concert_id: uuid.UUID

class TicketTypeUpdate(ApiModel):
    price: int | None = Field(None, ge=0, le=MAX_PRICE_YEN)
    total_quantity: int | None = Field(None, ge=0)

class TicketTypeRead(TicketTypeBase):
    id: uuid.UUID
    concert_id: uuid.UUID
    sold_quantity: int
    created_at: datetime

    model_config = {"from_attributes": True}
