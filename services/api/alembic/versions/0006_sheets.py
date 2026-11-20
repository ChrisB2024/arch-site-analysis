"""Sheets are artifacts too (spec §6.1, Phase 3).

A run's files were one per format. With diagrams a run has the site base in CAD formats
and a sheet per diagram per sheet format, so each artifact now says which layer it is:
`site_base`, or a diagram id such as `solid_void`.

- Existing rows are all site base files, so the column starts with that default. The
  check below keeps the default honest: a sheet left at `site_base` is refused.
- The storage key doesn't change: it is built from ids only, and the artifact's id
  already differs per layer.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

UPGRADE = (
    "ALTER TABLE artifacts ADD COLUMN layer text NOT NULL DEFAULT 'site_base'",
    # A name, never a path: it reaches a download URL.
    "ALTER TABLE artifacts ADD CONSTRAINT layer_is_a_name CHECK (layer ~ '^[a-z][a-z0-9_]{0,31}$')",
    # The site base is the CAD files; a diagram is the sheets.
    "ALTER TABLE artifacts ADD CONSTRAINT site_base_iff_cad "
    "CHECK ((layer = 'site_base') = (kind IN ('dxf', '3dm')))",
    "ALTER TABLE artifacts DROP CONSTRAINT artifacts_run_id_kind_key",
    "ALTER TABLE artifacts ADD CONSTRAINT one_file_per_layer_and_kind UNIQUE (run_id, layer, kind)",
)

# Only possible while no run has a sheet: the old unique key allows one file per kind.
DOWNGRADE = (
    "ALTER TABLE artifacts DROP CONSTRAINT one_file_per_layer_and_kind",
    "ALTER TABLE artifacts ADD CONSTRAINT artifacts_run_id_kind_key UNIQUE (run_id, kind)",
    "ALTER TABLE artifacts DROP CONSTRAINT site_base_iff_cad",
    "ALTER TABLE artifacts DROP CONSTRAINT layer_is_a_name",
    "ALTER TABLE artifacts DROP COLUMN layer",
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
