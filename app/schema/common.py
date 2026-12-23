"""Response models shared across routers."""

from app.schema.base import ApiModel


class MessageResponse(ApiModel):
    msg: str
