import os
import subprocess
import sys
import uuid

import pytest
import sqlalchemy
from sqlalchemy import text

from app.utils.hashing import hash_refresh_token

# ───────────────────────────────────────────────────────────────
# Migrations, run for real on a scratch database of their own. The rest of the integration suite
# only ever runs `upgrade head` from empty, so a broken downgrade or a data migration that
# mangles existing rows would go unnoticed until a deploy or a rollback. This walks the whole
# chain down to base and back up, and checks the refresh-token hashing migration (bugs.md #20)
# against a row that existed before it.
#
# Alembic runs in a subprocess: alembic/env.py takes its URL from app settings, which in this
# process already point at the shared test database.
# ───────────────────────────────────────────────────────────────

BEFORE_TOKEN_HASHING = "e8b4d6f0a2c5"


@pytest.fixture
def scratch_db():
    admin_url = os.environ["_ORIGINAL_DATABASE_URL"]
    test_url = sqlalchemy.engine.make_url(os.environ["DATABASE_URL"])
    name = f"{test_url.database}_migrations"
    assert name.endswith("_test_migrations")  # never anything but a throwaway database
    admin = sqlalchemy.create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = test_url.set(database=name)
    engine = sqlalchemy.create_engine(url)
    try:
        yield url, engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def alembic(url, *args):
    env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
    result = subprocess.run([sys.executable, "-m", "alembic", *args], env=env, capture_output=True, text=True)
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr[-3000:]}"
    return result.stdout


def query(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def test_every_migration_downgrades_and_upgrades_again(scratch_db):
    url, engine = scratch_db
    alembic(url, "upgrade", "head")
    head = query(engine, "SELECT version_num FROM alembic_version")[0][0]

    alembic(url, "downgrade", "base")
    assert query(engine, "SELECT count(*) FROM alembic_version")[0][0] == 0
    leftover = query(engine, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'")
    assert leftover == [], f"tables left after downgrading to base: {leftover}"

    alembic(url, "upgrade", "head")
    assert query(engine, "SELECT version_num FROM alembic_version")[0][0] == head


def test_hashing_keeps_existing_sessions_and_downgrade_clears_them(scratch_db):
    url, engine = scratch_db
    alembic(url, "upgrade", BEFORE_TOKEN_HASHING)
    raw = str(uuid.uuid4())
    with engine.begin() as conn:
        user_id = conn.execute(text(
            "INSERT INTO users (name, email, hashed_password, role, is_verified) "
            "VALUES ('m', 'migration@example.com', 'x', 'fan', true) RETURNING id"
        )).scalar()
        conn.execute(text(
            "INSERT INTO refresh_tokens (user_id, token, expires_at, revoked) "
            "VALUES (:u, :t, now() + interval '7 days', false)"
        ), {"u": user_id, "t": raw})

    alembic(url, "upgrade", "head")

    # Hashed in place with the digest the app computes, so the cookie issued before still works.
    assert query(engine, "SELECT token_hash FROM refresh_tokens") == [(hash_refresh_token(raw),)]
    assert query(engine, "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_refresh_tokens_token_hash'")[0][0] \
        .startswith("CREATE UNIQUE INDEX")

    alembic(url, "downgrade", BEFORE_TOKEN_HASHING)

    columns = {row[0] for row in query(engine, "SELECT column_name FROM information_schema.columns WHERE table_name = 'refresh_tokens'")}
    assert "token" in columns and "token_hash" not in columns
    assert query(engine, "SELECT count(*) FROM refresh_tokens")[0][0] == 0  # raw tokens can't be restored


BEFORE_COMPANY_ROLES = "c9e3a7b1d5f4"


def test_company_roles_backfill_keeps_everyones_access(scratch_db):
    # Rows as they could be before company roles: a manager with a company, a manager whose
    # company was deleted, and an admin promoted from manager who kept company_id.
    url, engine = scratch_db
    alembic(url, "upgrade", BEFORE_COMPANY_ROLES)
    with engine.begin() as conn:
        company = conn.execute(text("INSERT INTO management_companies (name) VALUES ('c') RETURNING id")).scalar()
        def user(email, role, company_id):
            return conn.execute(text(
                "INSERT INTO users (name, email, hashed_password, role, company_id, is_verified) "
                "VALUES ('u', :e, 'x', :r, :c, true) RETURNING id"
            ), {"e": email, "r": role, "c": company_id}).scalar()
        manager = user("m@example.com", "manager", company)
        orphan = user("o@example.com", "manager", None)
        admin = user("a@example.com", "admin", company)

    alembic(url, "upgrade", "head")

    rows = dict((r[0], (r[1], r[2])) for r in query(engine, "SELECT id, company_id, company_role FROM users"))
    assert rows[manager] == (company, "editor")  # exactly the access a manager had
    assert rows[orphan] == (None, None)            # still refused (no_company)
    assert rows[admin] == (None, None)             # an admin's leftover company is cleared
    assert query(engine, "SELECT is_active FROM management_companies") == [(True,)]

    alembic(url, "downgrade", BEFORE_COMPANY_ROLES)
    columns = {r[0] for r in query(engine, "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'")}
    assert "company_role" not in columns
    assert query(engine, "SELECT count(*) FROM pg_type WHERE typname = 'company_role_enum'") == [(0,)]


BEFORE_INTEGER_YEN = "1a6d3f8c2b47"


def test_integer_yen_rounds_prices_and_backfills_line_totals(scratch_db):
    # plans/integer-yen.md. Rows as they could be before: a fractional Float price, an order whose
    # lines (taxed per unit) add up to more than was charged (taxed per line), one whose lines add up,
    # and a legacy order whose total has nothing to do with its lines.
    url, engine = scratch_db
    alembic(url, "upgrade", BEFORE_INTEGER_YEN)
    with engine.begin() as conn:
        def one(sql, **params):
            return conn.execute(text(sql), params).scalar()
        fan = one("INSERT INTO users (name, email, hashed_password, role, is_verified) "
                  "VALUES ('f', 'yen@example.com', 'x', 'fan', true) RETURNING id")
        address = one("INSERT INTO shipping_addresses (id, user_id, address_line1, city, postal_code, state, country) "
                      "VALUES (gen_random_uuid(), :u, '1', 'Tokyo', '100', 'Tokyo', 'JP') RETURNING id", u=fan)
        category = one("INSERT INTO categories (id, name, is_resale_capped) VALUES (gen_random_uuid(), 'c', false) RETURNING id")
        product = one("INSERT INTO products (id, name, price, description, quantity, category_id) "
                      "VALUES (gen_random_uuid(), 'p', 1234.5, 'd', 9, :c) RETURNING id", c=category)

        def order(total, lines):
            order_id = one("INSERT INTO orders (id, user_id, shipping_address_id, total_price, status) "
                           "VALUES (gen_random_uuid(), :u, :a, :t, 'confirmed') RETURNING id", u=fan, a=address, t=total)
            for price, qty in lines:
                one("INSERT INTO orders_items (id, order_id, product_id, quantity, price) "
                    "VALUES (gen_random_uuid(), :o, :p, :q, :pr) RETURNING id", o=order_id, p=product, q=qty, pr=price)
            return order_id
        rounded_down = order(66.0, [(17.0, 2), (17.0, 2)])  # charged 2 x with_tax(30); lines say 68
        exact = order(3300.0, [(1100.0, 1), (1100.0, 2)])
        legacy = order(10.0, [(1100.0, 1), (1100.0, 1)])

    alembic(url, "upgrade", "head")

    assert query(engine, "SELECT price FROM products") == [(1235,)]  # half up, not float rounding
    types = dict(query(engine, "SELECT table_name || '.' || column_name, data_type FROM information_schema.columns "
                               "WHERE (table_name, column_name) IN (('products', 'price'), ('ticket_types', 'price'), "
                               "('orders', 'total_price'), ('orders_items', 'line_total'))"))
    assert types == {"products.price": "integer", "ticket_types.price": "integer",
                     "orders.total_price": "bigint", "orders_items.line_total": "bigint"}

    def line_totals(order_id):
        return sorted(r[0] for r in query(engine, "SELECT line_total FROM orders_items WHERE order_id = :o", o=order_id))
    assert sum(line_totals(rounded_down)) == 66 and line_totals(rounded_down) == [32, 34]
    assert line_totals(exact) == [1100, 2200]
    assert line_totals(legacy) == [1100, 1100]  # a negative line would be worse than a mismatch

    alembic(url, "downgrade", BEFORE_INTEGER_YEN)
    columns = {r[0] for r in query(engine, "SELECT column_name FROM information_schema.columns WHERE table_name = 'orders_items'")}
    assert "line_total" not in columns
    assert query(engine, "SELECT data_type FROM information_schema.columns "
                         "WHERE table_name = 'ticket_types' AND column_name = 'price'") == [("numeric",)]
