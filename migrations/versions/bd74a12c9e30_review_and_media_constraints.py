"""Review moderation and normalized media invariants.

Revision ID: bd74a12c9e30
Revises: 90b2c4d6e8f0
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "bd74a12c9e30"
down_revision: str | Sequence[str] | None = "90b2c4d6e8f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.add_column(
            sa.Column("moderation_status", sa.String(length=16), nullable=False,
                      server_default="pending")
        )
        batch.create_check_constraint(
            "review_moderation_status_valid",
            "moderation_status IN ('pending', 'published', 'hidden')",
        )
        batch.create_index("ix_reviews_moderation_status", ["moderation_status"])

    op.execute(
        "UPDATE reviews SET moderation_status = CASE "
        "WHEN is_approved = 1 THEN 'published' ELSE 'pending' END"
    )
    # Existing legacy records can contain duplicate primary flags.
    # Keep the earliest primary; assign one to products missing one.
    op.execute(
        "UPDATE product_images SET is_primary = 0 "
        "WHERE is_primary = 1 AND id NOT IN ("
        "SELECT MIN(id) FROM product_images WHERE is_primary = 1 GROUP BY product_id)"
    )
    op.execute(
        "UPDATE product_images SET is_primary = 1 "
        "WHERE id IN ("
        "SELECT MIN(id) FROM product_images GROUP BY product_id"
        ") AND product_id NOT IN ("
        "SELECT product_id FROM product_images WHERE is_primary = 1)"
    )
    op.create_index(
        "uq_product_image_primary", "product_images", ["product_id"], unique=True,
        sqlite_where=sa.text("is_primary = 1"),
    )
    op.drop_index("ix_media_assets_checksum", table_name="media_assets")
    op.create_index("ix_media_assets_checksum", "media_assets", ["checksum"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_media_assets_checksum", table_name="media_assets")
    op.create_index("ix_media_assets_checksum", "media_assets", ["checksum"], unique=False)
    op.drop_index("uq_product_image_primary", table_name="product_images")
    with op.batch_alter_table("reviews") as batch:
        batch.drop_index("ix_reviews_moderation_status")
        batch.drop_constraint("review_moderation_status_valid", type_="check")
        batch.drop_column("moderation_status")
