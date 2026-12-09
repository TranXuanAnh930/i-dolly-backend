"""add company_role to users

Revision ID: 33f46beaa058
Revises: c9e3a7b1d5f4
Create Date: 2026-12-09 00:00:00.000000

What a manager may do inside their company: owner, editor or viewer (plans/rbac-redesign.md
§3.1). Nullable: only a manager with a company has one. The next migration fills it in, and the one
after makes it a CHECK constraint.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

company_role_enum = postgresql.ENUM("owner", "editor", "viewer", name="company_role_enum", create_type=False)

# revision identifiers, used by Alembic.
revision: str = '33f46beaa058'
down_revision: Union[str, Sequence[str], None] = 'c9e3a7b1d5f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            CREATE TYPE company_role_enum AS ENUM ('owner', 'editor', 'viewer');
        EXCEPTION
            WHEN duplicate_object THEN NULL;
        END $$;
        """
    ))
    op.add_column("users", sa.Column("company_role", company_role_enum, nullable=True))


def downgrade() -> None:
    op.drop_column("users", "company_role")
    op.execute(sa.text("DROP TYPE IF EXISTS company_role_enum"))
