import uuid
from datetime import datetime

from app.schema.base import ApiModel


class LotteryResult(ApiModel):
    concert_id: uuid.UUID
    won_user_ids: list[uuid.UUID]
    lost_user_ids: list[uuid.UUID]
    drawn_at: datetime