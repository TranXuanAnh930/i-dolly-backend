"""backfill company roles

Revision ID: 5923efdf2e5a
Revises: 33f46beaa058
Create Date: 2026-12-09 00:00:00.000000

Every manager with a company becomes an editor: exactly what a manager could do before company
roles, so nobody's access changes. A company keeps no owner until an admin names one. Anyone who
isn't a manager loses their company_id (admins promoted from manager kept theirs). A manager
without a company keeps both columns empty and stays refused (no_company).

The downgrade clears company_role but can't give a promoted admin their old company_id back.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5923efdf2e5a'
down_revision: Union[str, Sequence[str], None] = '33f46beaa058'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        "UPDATE users SET company_role = 'editor' WHERE role = 'manager' AND company_id IS NOT NULL"
    ))
    op.execute(sa.text("UPDATE users SET company_id = NULL WHERE role <> 'manager' AND company_id IS NOT NULL"))


def downgrade() -> None:
    op.execute(sa.text("UPDATE users SET company_role = NULL"))
