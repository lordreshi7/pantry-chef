"""Offline MySQL rendering and explicitly targeted online migrations."""

import os

from alembic import context
from sqlalchemy import URL, create_engine, pool

from app import models
from app.database import Base


target_metadata = Base.metadata


#========================
#Migration connection
#========================

def migration_url() -> URL:
    """Require dedicated settings. Never fall back to the application account."""
    def required(key: str) -> str:
        value = os.getenv("MIGRATION_DB_" + key, "")
        if not value.strip():
            raise RuntimeError("Missing migration setting: " + key)
        return value

    user = required("USER")
    if user.strip().casefold() in {"root", os.getenv("DB_USER", "").strip().casefold()}:
        raise RuntimeError("A separate non-root migration account is required")
    database = required("NAME")
    if context.get_x_argument(as_dictionary=True).get("target") != database:
        raise RuntimeError("Provide -x target matching the migration database")
    port = required("PORT")
    if not port.isascii() or not port.isdigit() or len(port) > 5 or not 1 <= int(port) <= 65535:
        raise RuntimeError("Invalid migration port")
    return URL.create(
        "mysql+pymysql", username=user, password=required("PASSWORD"),
        host=required("HOST"), port=int(port), database=database,
        query={"charset": "utf8mb4"}
    )


def run_offline() -> None:
    """Render SQL without constructing an engine or reading connection settings."""
    context.configure(
        dialect_name="mysql", target_metadata=target_metadata,
        literal_binds=True, transactional_ddl=False
    )
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    """Use a short-lived migration engine independent of the runtime pool."""
    engine = create_engine(migration_url(), poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection, target_metadata=target_metadata,
                compare_type=True, transactional_ddl=False
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
