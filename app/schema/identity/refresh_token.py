import uuid
from datetime import datetime

from app.schema.base import ApiModel


class RefreshTokenCreate(ApiModel):

    id : uuid.UUID
    user_id : uuid.UUID
    token_hash : str
    expires_at : datetime
    created_at : datetime

class RefreshTokenRead(RefreshTokenCreate):
    pass
