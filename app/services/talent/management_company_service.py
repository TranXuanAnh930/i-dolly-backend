import uuid

from sqlalchemy.orm import Session

from app.db.models.events import Concert
from app.db.models.identity import Users
from app.db.models.talent import Group, Idol, ManagementCompany
from app.exception.common import ConflictError, NotFoundError
from app.schema.identity import UserRole
from app.schema.talent import ManagementCompanyBase, ManagementCompanyCreate


class ManagementCompanyService:

    @staticmethod
    def add_company(db: Session, company: ManagementCompanyCreate) -> ManagementCompany:
        db_company = ManagementCompany(**company.model_dump())
        db.add(db_company)
        db.commit()
        db.refresh(db_company)
        return db_company

    @staticmethod
    def get_companies(db: Session) -> list[ManagementCompany]:
        return db.query(ManagementCompany).all()

    @staticmethod
    def get_company(db: Session, id: uuid.UUID) -> ManagementCompany | None:
        return db.get(ManagementCompany, id)

    @staticmethod
    def update_company(db: Session, id: uuid.UUID, data: ManagementCompanyBase) -> ManagementCompany:
        db_company = db.get(ManagementCompany, id)
        if not db_company:
            raise NotFoundError("Management company not found")
        db_company.name = data.name
        db_company.description = data.description
        db_company.contact_email = data.contact_email
        db.commit()
        db.refresh(db_company)
        return db_company

    @staticmethod
    def set_company_active(db: Session, id: uuid.UUID, is_active: bool) -> ManagementCompany:
        """Deactivate or reactivate a company. A deactivated company's managers are refused on
        every staff route; its public pages stay as they are."""
        db_company = db.get(ManagementCompany, id)
        if not db_company:
            raise NotFoundError("Management company not found")
        db_company.is_active = is_active
        db.commit()
        db.refresh(db_company)
        return db_company

    @staticmethod
    def delete_company(db: Session, id: uuid.UUID) -> bool:
        # The row lock makes the check and the delete atomic: adding a manager, concert, idol or
        # group references the company, which waits for this lock (and fails once it's deleted).
        db_company = db.get(ManagementCompany, id, with_for_update=True)
        if not db_company:
            return False
        # Only an empty company may go. Otherwise the delete would fail on concerts', idols' and
        # groups' NOT NULL company_id, or succeed and leave its managers without a company.
        # Products need no check of their own: a company's products belong to its idols/groups.
        # Soft-deleted idols and groups and cancelled concerts still count: their history stays.
        if ManagementCompanyService._has_dependents(db, id):
            raise ConflictError(
                "This company has concerts, idols, groups or managers, so it can't be deleted",
                code="company_not_empty",
            )
        db.delete(db_company)
        db.commit()
        return True

    @staticmethod
    def _has_dependents(db: Session, id: uuid.UUID) -> bool:
        managers = db.query(Users.id).filter(Users.company_id == id, Users.role == UserRole.manager)
        return db.query(managers.exists()).scalar() or any(
            db.query(db.query(model.id).filter(model.company_id == id).exists()).scalar()
            for model in (Concert, Idol, Group)
        )
