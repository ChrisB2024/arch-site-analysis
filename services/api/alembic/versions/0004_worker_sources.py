"""Let the worker record the source versions its snapshot contains (spec §6.1, §10.3).

A run credits its sources through `run_sources`, which points at `sources`. Those rows
come from the snapshot's manifest, and the worker is the service that opens the snapshot
to run against it, so it mirrors them in at start-up. Insert only: a source version, once
recorded, is never changed by an app role.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT INSERT ON sources TO app_worker")


def downgrade() -> None:
    op.execute("REVOKE INSERT ON sources FROM app_worker")
