import uuid

from pydantic import Field

from app.schema.base import ApiModel


class CartItem(ApiModel):
    quantity : int = Field(..., ge=1)
    product_id : uuid.UUID

class CartOut(CartItem):
    user_id : uuid.UUID

class CartRead(CartOut):
    id : uuid.UUID
    total_price : int
    price : int

    model_config = {"from_attributes": True}

class CartDetailRead(ApiModel):
    items: list[CartRead]
    total_price: int