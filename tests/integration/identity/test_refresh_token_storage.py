import pytest
from fastapi.testclient import TestClient

from app.db.models.identity import RefreshToken
from app.utils.hashing import hash_refresh_token
from main import app

# ───────────────────────────────────────────────────────────────
# Refresh tokens at rest (bugs.md #20). The table holds the SHA-256 of each token; the raw value
# only exists in the client's cookie. So a copy of the table can't be used to log in, while login,
# refresh and logout work as before.
# ───────────────────────────────────────────────────────────────

client = TestClient(app)


@pytest.fixture
def fan(seed):
    return seed.user("fan")


def login(user):
    res = client.post("/account/login", data={"username": user.email, "password": "password123"})
    assert res.status_code == 200, res.json()
    # The cookie is secure=True, so TestClient won't replay it over http: it is passed explicitly.
    return res.cookies.get("refresh_token")


def stored_tokens(seed, user):
    seed.db.expire_all()
    return seed.db.query(RefreshToken).filter(RefreshToken.user_id == user.id).all()


def test_the_table_holds_the_hash_not_the_token(seed, fan):
    cookie = login(fan)

    rows = stored_tokens(seed, fan)
    assert len(rows) == 1
    assert rows[0].token_hash == hash_refresh_token(cookie)
    assert rows[0].token_hash != cookie


def test_a_stored_hash_can_not_be_used_as_a_cookie(seed, fan):
    login(fan)
    leaked = stored_tokens(seed, fan)[0].token_hash

    assert client.post("/account/refresh", cookies={"refresh_token": leaked}).status_code == 401
    assert client.post("/profile/logout", cookies={"refresh_token": leaked}).status_code == 404


def test_refresh_then_logout_with_the_cookie(seed, fan):
    # Guard: the cookie still works for refresh, and logout revokes the stored row.
    cookie = login(fan)

    refreshed = client.post("/account/refresh", cookies={"refresh_token": cookie})
    assert refreshed.status_code == 200
    new_cookie = refreshed.cookies.get("refresh_token")

    assert client.post("/profile/logout", cookies={"refresh_token": new_cookie}).status_code == 200
    assert client.post("/account/refresh", cookies={"refresh_token": new_cookie}).status_code == 401
    assert all(row.revoked for row in stored_tokens(seed, fan))
