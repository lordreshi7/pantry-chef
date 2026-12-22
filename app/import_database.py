"""Restrict the import commands to their designated local CRUD accounts."""

from getpass import getpass
from sqlalchemy import URL, create_engine, text
from sqlalchemy.orm import sessionmaker

from app import database


def import_sessions(target: str) -> sessionmaker:
    """Check the configured endpoint before opening a connection."""
    if target == "pc1cverify":
        user = "pc1capp"
        url = URL.create("mysql+pymysql", username=user, password=getpass("Runtime account: "),
                         host="127.0.0.1", port=3306, database=target, query={"charset": "utf8mb4"})
        factory = sessionmaker(create_engine(url, hide_parameters=True), autoflush=False)
    elif target == "pantry_chef":
        user = "pantry_user"
        url = database.get_database_url()
        if (url.host not in {"localhost", "127.0.0.1"} or url.port != 3306
                or url.username != user or url.database != target):
            raise ValueError("Unexpected runtime configuration")
        factory = database.get_session_factory()
    else:
        raise ValueError("Unexpected database")
    with factory() as session:
        actual = session.execute(text(
            "SELECT DATABASE(), SUBSTRING_INDEX(CURRENT_USER(), '@', 1), @@port, @@foreign_key_checks"
        )).one()
        if tuple(actual) != (target, user, 3306, 1):
            raise RuntimeError("Runtime preflight failed")
    return factory
