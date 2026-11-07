"""Baseline: assert the extensions created by infra/postgres/init exist.

Extensions need superuser rights, so the init script creates them, not this migration.
This revision fails loudly if that step was skipped.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

REQUIRED_EXTENSIONS = {"postgis", "citext"}


def upgrade() -> None:
    rows = op.get_bind().execute(sa.text("SELECT extname FROM pg_extension"))
    missing = REQUIRED_EXTENSIONS - {row[0] for row in rows}
    if missing:
        raise RuntimeError(
            f"missing extensions {sorted(missing)}: the db init script must run as superuser"
        )


def downgrade() -> None:
    pass
