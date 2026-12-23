import uuid
from datetime import datetime
from enum import Enum

from app.schema.base import ApiModel
from app.schema.marketplace.shipping import ShippingAddress, ShippingStatusResponse


class OrderStatus(str, Enum):
    pending = "pending"
    confirmed = "confirmed"
    cancelled = "cancelled"

class OrderItem(ApiModel):
    order_id : uuid.UUID
    product_id : uuid.UUID
    quantity : int
    price : int  # unit price, tax included
    line_total : int  # what was charged for the line, tax included
    # From the product row, whether or not it is still on sale.
    product_name : str

    model_config = {"from_attributes" : True}

class Order(ApiModel):
    id : uuid.UUID
    user_id : uuid.UUID
    shipping_address_id :uuid.UUID
    total_price : int
    status : OrderStatus
    created_at : datetime
    items : list[OrderItem]
    shippingstatus : ShippingStatusResponse
    shippingaddress : ShippingAddress

    model_config = {"from_attributes" : True}

# --- manager/admin orders page (GET /order/manager-orders-page): orders containing at least one
# of the company's products, newest first, with `items` limited to that company's line items.

class ManagerOrderItemRead(ApiModel):
    product_id: uuid.UUID
    product_name: str
    quantity: int
    price: int

class ManagerOrderRead(ApiModel):
    id: uuid.UUID
    buyer_name: str
    buyer_email: str
    status: OrderStatus
    created_at: datetime
    items: list[ManagerOrderItemRead]
    company_total: int
    # None if the order has no ShippingStatus row.
    shippingstatus: ShippingStatusResponse | None

class ManagerOrdersPageRead(ApiModel):
    page: int
    limit: int
    count: int
    data: list[ManagerOrderRead]