"""Helpers for the team and invitation tests. Not a test module (leading underscore)."""

import re
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.db.models.identity import RefreshToken, Users
from app.services.identity.auth_service import AuthService
from main import app

client = TestClient(app)

OWN = "/companies/me/invitations"


def admin_path(company_id) -> str:
    return f"/admin/companies/{company_id}/invitations"


def new_email() -> str:
    return f"invitee-{uuid.uuid4()}@example.com"


class Sent:
    """An invitation request's response, and the email it queued (if any)."""

    def __init__(self, response, send):
        self.response = response
        self.emails = [call.kwargs["args"] for call in send.call_args_list]

    @property
    def token(self) -> str:
        (_, _, body), = self.emails
        return re.search(r"/invite/accept\?token=([\w-]+)", body).group(1)


def invite(headers, email, company_role="editor", path=OWN) -> Sent:
    with patch("app.celery_app.celery_app.send_task") as send:
        res = client.post(path, json={"email": email, "company_role": company_role}, headers=headers)
    return Sent(res, send)


def resend(headers, invitation_id, path=OWN) -> Sent:
    with patch("app.celery_app.celery_app.send_task") as send:
        res = client.post(f"{path}/{invitation_id}/resend", headers=headers)
    return Sent(res, send)


def accept(seed, token, name="Invitee", password="secret123"):
    """POST /invitations/accept; registers a created account for cleanup."""
    res = client.post("/invitations/accept", json={"token": token, "name": name, "password": password})
    if res.status_code == 201:
        seed.track(Users, uuid.UUID(res.json()["id"]))
    return res


def open_session(seed, user) -> None:
    """Give the user a live refresh token, as logging in would."""
    AuthService.create_tokens(seed.db, user)


def live_sessions(seed, user) -> int:
    seed.db.expire_all()
    return seed.db.query(RefreshToken).filter(RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False)).count()


def reload(seed, model, pk):
    seed.db.expire_all()
    return seed.db.get(model, pk)
