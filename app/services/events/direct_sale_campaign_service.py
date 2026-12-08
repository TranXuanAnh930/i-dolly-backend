import uuid

from sqlalchemy.orm import Session

from app.authz import Permission, authorize
from app.authz.ownership import company_of_ticket_type
from app.db.models.events import Concert, DirectSaleCampaign, TicketType
from app.db.models.identity import Users
from app.exception.common import BadRequestError, NotFoundError
from app.schema.events import DirectSaleCampaignCreate, DirectSaleCampaignUpdate
from app.schema.events.ticket_type import SaleMethod


class DirectSaleCampaignService:

    # Company-scoped via ticket_type -> concert.company_id.

    @staticmethod
    def add_campaign(db: Session, data: DirectSaleCampaignCreate, current_user: Users) -> DirectSaleCampaign:
        ticket_type = db.get(TicketType, data.ticket_type_id)
        if not ticket_type:
            raise NotFoundError("Ticket type not found")
        if ticket_type.sale_method != SaleMethod.direct:
            raise BadRequestError("Direct sale campaigns can only be attached to a direct-sale ticket type")
        concert = db.get(Concert, ticket_type.concert_id)
        if not concert:
            raise NotFoundError("Concert not found")
        authorize(current_user, Permission.event_manage, concert.company_id, "Managers can only manage direct sale campaigns for their own company's concerts")
        db_campaign = DirectSaleCampaign(**data.model_dump())
        db.add(db_campaign)
        db.commit()
        db.refresh(db_campaign)
        return db_campaign

    @staticmethod
    def get_campaigns(db: Session, ticket_type_id: uuid.UUID) -> list[DirectSaleCampaign]:
        return db.query(DirectSaleCampaign).filter(DirectSaleCampaign.ticket_type_id == ticket_type_id).all()

    @staticmethod
    def get_campaign(db: Session, id: uuid.UUID) -> DirectSaleCampaign | None:
        return db.get(DirectSaleCampaign, id)

    @staticmethod
    def update_campaign(db: Session, id: uuid.UUID, data: DirectSaleCampaignUpdate, current_user: Users) -> DirectSaleCampaign:
        db_campaign = db.get(DirectSaleCampaign, id)
        if not db_campaign:
            raise NotFoundError("Direct sale campaign not found")
        company_id = company_of_ticket_type(db, db_campaign.ticket_type_id)
        authorize(current_user, Permission.event_manage, company_id, "Managers can only manage direct sale campaigns for their own company's concerts")
        db_campaign.sale_start_at = data.sale_start_at
        db_campaign.sale_end_at = data.sale_end_at
        if data.status is not None:
            db_campaign.status = data.status
        db.commit()
        db.refresh(db_campaign)
        return db_campaign

    @staticmethod
    def delete_campaign(db: Session, id: uuid.UUID, current_user: Users) -> DirectSaleCampaign:
        db_campaign = db.get(DirectSaleCampaign, id)
        if not db_campaign:
            raise NotFoundError("Direct sale campaign not found")
        company_id = company_of_ticket_type(db, db_campaign.ticket_type_id)
        authorize(current_user, Permission.event_manage, company_id, "Managers can only manage direct sale campaigns for their own company's concerts")
        db.delete(db_campaign)
        db.commit()
        return db_campaign
