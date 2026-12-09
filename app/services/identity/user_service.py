import uuid
from typing import Literal

from sqlalchemy.orm import Session

from app.authz import Permission, Principal
from app.config.settings import settings
from app.db.models.identity import RefreshToken, Users
from app.db.models.talent import ManagementCompany
from app.exception.common import BadRequestError, NotFoundError
from app.schema.identity import CompanyMembership, ManagerCreate, MeOut, UserOut, UserRole
from app.schema.shared import AuditAction, AuditTarget, NotificationType
from app.services.identity.membership import ensure_owner_remains, revoke_sessions
from app.services.shared import audit
from app.services.shared.notification_service import NotificationService
from app.utils.email_dispatch import dispatch_email
from app.utils.email_templates import EmailTemplate
from app.utils.hashing import hash_password, hash_refresh_token, verify_password
from app.utils.jwt_manager import (
    create_password_reset_token,
    decode_password_reset_token,
    password_fingerprint_matches,
)


class UserService:

    @staticmethod
    def profile(user: Users) -> MeOut:
        """The account with its company and the permissions it holds now (none for a deactivated
        company), listed in Permission's order."""
        principal = Principal.from_user(user)
        company = None
        if user.company_id is not None and user.company is not None:
            company = CompanyMembership(id=user.company.id, name=user.company.name, role=user.company_role,
                                        is_active=user.company.is_active)
        return MeOut(
            **UserOut.model_validate(user, from_attributes=True).model_dump(),
            company=company,
            permissions=[permission.value for permission in Permission if principal.has(permission)],
        )

    @staticmethod
    def change_password_process(db: Session, user:Users, old_password: str, new_password: str) -> bool | None:
        password_verification = verify_password(old_password, user.hashed_password)
        if not password_verification:
            return None
        user.hashed_password = hash_password(new_password)
        # Revoke every refresh token, so a stolen one stops working too. The router then issues
        # the caller a fresh session.
        revoke_sessions(db, user.id)
        db.commit()
        db.refresh(user)
        return True

    @staticmethod
    def reset_password_process(db: Session, email: str) -> Literal[True]:
        # Always returns True so the endpoint can't be used to discover registered emails.
        user = db.query(Users).filter(Users.email == email).first()
        if user:
            token = create_password_reset_token(user.id, user.hashed_password)
            # Links to the frontend's reset page, which submits the token to POST /profile/set-password.
            link = f"{settings.FRONTEND_BASE_URL}/reset-password?token={token}"
            email_body = EmailTemplate.RESET_PASSWORD.render(email=user.email, link=link)
            dispatch_email(user.email, EmailTemplate.RESET_PASSWORD.subject, email_body)
        return True

    @staticmethod
    def verify_rtoken(db: Session, token: str, new_password: str) -> bool | None:
        decoded = decode_password_reset_token(token)
        if not decoded:
            return False
        user_id, fingerprint = decoded
        user = db.query(Users).filter(Users.id == user_id).first()
        if not user:
            return None
        # Single use: the link only works while the password is still the one it was issued for.
        if not password_fingerprint_matches(fingerprint, user.hashed_password):
            return False
        user.hashed_password = hash_password(new_password)
        # Revoke all refresh tokens so existing sessions end with the reset.
        revoke_sessions(db, user.id)
        # Security notice that the password was changed.
        NotificationService.create_notification(db, user.id, NotificationType.password_reset)
        db.commit()
        db.refresh(user)
        return True

    @staticmethod
    def promote_admin(db: Session, user_id: uuid.UUID, actor: Users) -> bool | None:
        """Raises ConflictError (`last_owner`) for a company's last owner while it has members."""
        user = db.get(Users, user_id)
        if not user:
            return None
        # role is what the authz checks read; is_admin is a deprecated column kept in sync until it's
        # dropped.
        if user.role == UserRole.admin:
            return False
        ensure_owner_remains(db, user, stays_owner=False, stays_member=False)
        audit.record(db, actor, AuditAction.user_role_changed, AuditTarget.user, user.id, company_id=user.company_id,
                     changes=audit.diff({"role": user.role, "company_id": user.company_id, "company_role": user.company_role},
                                        {"role": UserRole.admin, "company_id": None, "company_role": None}))
        user.role = UserRole.admin
        user.is_admin = True
        # Admins act on every company; a company and its role are a manager's attributes.
        user.company_id = None
        user.company_role = None
        revoke_sessions(db, user.id)
        db.commit()
        db.refresh(user)
        return True

    @staticmethod
    def create_manager_user(db: Session, data: ManagerCreate, actor: Users) -> Users:
        """Admin-only: create a manager account for a company.

        Raises BadRequestError for a taken email, NotFoundError for a missing company."""
        if db.query(Users).filter(Users.email == data.email).first():
            raise BadRequestError("Email already registered", code="email_taken")
        if not db.get(ManagementCompany, data.company_id):
            raise NotFoundError("Management company not found")
        new_user = Users(
            id=uuid.uuid4(),  # set now: the audit event refers to it before the flush
            name=data.name,
            email=data.email,
            hashed_password=hash_password(data.password),
            role=UserRole.manager,
            company_id=data.company_id,
            company_role=data.company_role,
            is_verified=False,
        )
        db.add(new_user)
        audit.record(db, actor, AuditAction.user_created, AuditTarget.user, new_user.id, company_id=data.company_id,
                     changes=audit.diff({}, {"role": UserRole.manager, "company_id": data.company_id,
                                             "company_role": data.company_role}))
        db.commit()
        db.refresh(new_user)
        return new_user

    @staticmethod
    def revoke_token(db:Session, token: str) -> bool:
        db_token = db.query(RefreshToken).filter(RefreshToken.token_hash == hash_refresh_token(token)).first()
        if not db_token:
            return False
        db_token.revoked = True
        db.commit()
        db.refresh(db_token)
        return True

    @staticmethod
    def delete_user(db:Session, user_id:uuid.UUID) -> bool | None:
        """Raises ConflictError (`last_owner`) for a company's last owner while it has members."""
        db_user = db.get(Users, user_id)
        if not db_user:
            return None
        ensure_owner_remains(db, db_user, stays_owner=False, stays_member=False)
        if db_user.role != UserRole.fan:
            # Staff accounts only: a fan deleting their account isn't an authorization change.
            audit.record(db, db_user, AuditAction.user_deleted, AuditTarget.user, db_user.id, company_id=db_user.company_id,
                         changes=audit.diff({"role": db_user.role, "company_role": db_user.company_role}, {}))
        db.delete(db_user)
        db.commit()
        return True
