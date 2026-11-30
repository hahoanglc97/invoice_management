"""Persist versioned owner operations settings."""
from alembic import op

revision = "0007_operations"
down_revision = "0006_queries"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE app_settings (
        singleton boolean PRIMARY KEY CHECK(singleton),
        configuration jsonb NOT NULL CHECK(jsonb_typeof(configuration)='object'),
        version bigint NOT NULL CHECK(version>0),
        updated_at timestamptz NOT NULL DEFAULT now()
    );
    INSERT INTO app_settings VALUES (true,'{}',1,now());
    GRANT SELECT,UPDATE ON app_settings TO invoice_app;
    """)


def downgrade():
    op.execute("DROP TABLE app_settings")
