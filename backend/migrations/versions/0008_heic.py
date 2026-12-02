"""Allow preserved HEIC invoice originals."""
from alembic import op

revision = "0008_heic"
down_revision = "0007_operations"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    ALTER TABLE file_assets DROP CONSTRAINT file_assets_mime_type_check,
        ADD CONSTRAINT file_assets_mime_type_check
        CHECK (mime_type IN ('image/jpeg', 'image/png', 'image/webp', 'image/heic'))
    """)


def downgrade():
    op.execute("""
    ALTER TABLE file_assets DROP CONSTRAINT file_assets_mime_type_check,
        ADD CONSTRAINT file_assets_mime_type_check
        CHECK (mime_type IN ('image/jpeg', 'image/png', 'image/webp'))
    """)
