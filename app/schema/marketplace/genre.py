import uuid

from pydantic import Field

from app.schema.base import ApiModel


class GenreBase(ApiModel):
    name: str = Field(..., min_length=1, max_length=100)

class GenreCreate(GenreBase):
    pass

class GenreRead(GenreBase):
    id: uuid.UUID

    model_config = {"from_attributes": True}

class AlbumGenreAssign(ApiModel):
    product_id: uuid.UUID
    genre_id: uuid.UUID

class AlbumGenreRead(ApiModel):
    product_id: uuid.UUID
    genre_id: uuid.UUID

    model_config = {"from_attributes": True}
