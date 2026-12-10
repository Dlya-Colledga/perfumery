"""Add publication, SEO, ordering and brand cover to catalog taxonomy.

Revision ID: c82f1a6b3d49
Revises: bd74a12c9e30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c82f1a6b3d49"
down_revision: str | Sequence[str] | None = "bd74a12c9e30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # SQLite can add these columns without rebuilding parent tables referenced
    # by products. In particular, no foreign-key disabling or row copy is needed.
    for table in ("brands", "categories"):
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'published' "
            f"CONSTRAINT {table}_status_valid CHECK (status IN ('draft', 'published', 'archived'))"
        )
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0 "
            f"CONSTRAINT {table}_sort_order_nonnegative CHECK (sort_order >= 0)"
        )
        op.add_column(table, sa.Column("meta_title", sa.String(255), nullable=True))
        op.add_column(table, sa.Column("meta_description", sa.Text(), nullable=True))
        op.create_index(f"ix_{table}_status", table, ["status"])
    op.execute("ALTER TABLE brands ADD COLUMN media_asset_id INTEGER REFERENCES media_assets(id)")
    op.create_index("ix_brands_media_asset_id", "brands", ["media_asset_id"])


def downgrade() -> None:
    op.drop_index("ix_brands_media_asset_id", table_name="brands")
    op.drop_column("brands", "media_asset_id")
    for table in ("categories", "brands"):
        op.drop_index(f"ix_{table}_status", table_name=table)
        for column in ("meta_description", "meta_title", "sort_order", "status"):
            op.drop_column(table, column)
