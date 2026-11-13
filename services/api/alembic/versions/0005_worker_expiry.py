"""Let the worker expire runs (spec §4.1, §4.3, §10.3).

Thirty days after a run finishes, the worker deletes its files from storage, marks it
`expired`, and deletes its artifact rows. To do that it reads the storage keys of a
run's artifacts, and nothing else about them.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT SELECT (run_id, storage_key) ON artifacts TO app_worker")
    op.execute("GRANT DELETE ON artifacts TO app_worker")


def downgrade() -> None:
    op.execute("REVOKE DELETE ON artifacts FROM app_worker")
    op.execute("REVOKE SELECT (run_id, storage_key) ON artifacts FROM app_worker")
