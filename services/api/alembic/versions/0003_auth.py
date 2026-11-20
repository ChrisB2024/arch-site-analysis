"""Auth: the columns fastapi-users needs on `users`, and the `sessions` table (spec §16-4).

- `is_verified` replaces the draft's `email_verified_at`: the library owns that flag, and
  two columns saying the same thing could disagree.
- `is_superuser` exists only because the library's user model requires it. v1 has no
  admin, and the check makes one impossible to create.
- `sessions` stores the SHA-256 of each session token, never the token: a leaked
  database or backup can't be replayed as logged-in cookies.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE users
    DROP COLUMN email_verified_at,
    ADD COLUMN hashed_password text NOT NULL,
    ADD COLUMN is_active boolean NOT NULL DEFAULT true,
    ADD COLUMN is_verified boolean NOT NULL DEFAULT false,
    ADD COLUMN is_superuser boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT no_superusers CHECK (NOT is_superuser);

CREATE TABLE sessions (
    token_hash  char(64) PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    user_id     uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL
);
CREATE INDEX sessions_user_id ON sessions (user_id);
CREATE INDEX sessions_expires_at ON sessions (expires_at);

GRANT SELECT, INSERT, DELETE ON sessions TO app_api
"""

DOWN = """
DROP TABLE sessions;
ALTER TABLE users
    DROP CONSTRAINT no_superusers,
    DROP COLUMN is_superuser,
    DROP COLUMN is_verified,
    DROP COLUMN is_active,
    DROP COLUMN hashed_password,
    ADD COLUMN email_verified_at timestamptz
"""


def _run(block: str) -> None:
    # One statement per round trip (asyncpg). No statement above contains a ";".
    for statement in block.split(";"):
        if statement.strip():
            op.execute(statement)


def upgrade() -> None:
    _run(UP)


def downgrade() -> None:
    _run(DOWN)
