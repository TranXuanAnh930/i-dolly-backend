import uuid

from app.schema.base import ApiModel


# A product's resolved artist: an idol or a group. color_hex is set only for idols with a color;
# otherwise the client picks a fallback color.
class ArtistRef(ApiModel):
    type: str  # 'idol' | 'group'
    id: uuid.UUID
    name: str
    color_hex: str | None = None
