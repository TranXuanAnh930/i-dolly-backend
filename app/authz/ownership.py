"""Which company a resource belongs to. None means it has none: an ownerless product, or a row
that's gone. Callers that must tell "missing" from "ownerless" look the row up first.

Each resolver does the same lookups, in the same order, as the service helper it replaced."""
import uuid

from sqlalchemy.orm import Session

from app.db.models.events import Concert, TicketType
from app.db.models.marketplace import AlbumDetail, MerchDetail
from app.db.models.talent import Group, Idol


def company_of_artist(db: Session, idol_id: uuid.UUID | None, group_id: uuid.UUID | None) -> uuid.UUID | None:
    """An idol's company, else a group's."""
    if idol_id is not None:
        idol = db.get(Idol, idol_id)
        return idol.company_id if idol else None
    if group_id is not None:
        group = db.get(Group, group_id)
        return group.company_id if group else None
    return None


def company_of_product(db: Session, product_id: uuid.UUID) -> uuid.UUID | None:
    """Through the product's album or merch detail; None for a product with neither (ownerless)."""
    album = db.get(AlbumDetail, product_id)
    if album:
        return company_of_artist(db, album.idol_id, album.group_id)
    merch = db.get(MerchDetail, product_id)
    if merch:
        return company_of_artist(db, merch.idol_id, merch.group_id)
    return None


def company_of_ticket_type(db: Session, ticket_type_id: uuid.UUID) -> uuid.UUID | None:
    ticket_type = db.get(TicketType, ticket_type_id)
    if not ticket_type:
        return None
    concert = db.get(Concert, ticket_type.concert_id)
    return concert.company_id if concert else None
