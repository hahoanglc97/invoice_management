from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.core.config import database_url

SCHEMA_REVISION = "0007_operations"


def runtime_engine(*, worker: bool = False) -> Engine:
    return create_engine(
        database_url(),
        pool_size=2 if worker else 3,
        max_overflow=0 if worker else 1,
        pool_timeout=2,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2, "options": "-c timezone=UTC -c statement_timeout=3000"},
    )


def check_database(engine: Engine) -> bool:
    with engine.connect() as connection:
        revisions = connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        if revisions != [SCHEMA_REVISION]:
            return False
        connection.execute(text("SELECT token_digest FROM auth_sessions LIMIT 0"))
        return connection.execute(text("SELECT id FROM users WHERE singleton")).scalar() is not None
