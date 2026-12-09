"""check constraints on users.company_id / company_role

Revision ID: 7844a3f619ea
Revises: 5923efdf2e5a
Create Date: 2026-12-09 00:00:00.000000

A company and a company role come together, and only on a manager (plans/rbac-redesign.md §3.2).
Single-row checks: a promoted admin can no longer keep a company, and a manager can't have a
company without a role.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7844a3f619ea'
down_revision: Union[str, Sequence[str], None] = '5923efdf2e5a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_users_company_and_role_together", "users", "(company_id IS NULL) = (company_role IS NULL)"
    )
    op.create_check_constraint(
        "ck_users_company_role_managers_only", "users", "company_role IS NULL OR role = 'manager'"
    )


def downgrade() -> None:
    op.drop_constraint("ck_users_company_role_managers_only", "users", type_="check")
    op.drop_constraint("ck_users_company_and_role_together", "users", type_="check")
