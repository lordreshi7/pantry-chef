"""Operator-only application migration. No downgrade or automatic retry."""

import argparse
from getpass import getpass
import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import URL, create_engine, text
from sqlalchemy.pool import NullPool


TARGET = "pantry_chef"
REVISION = "0001_recipes"
ROOT = Path(__file__).resolve().parents[1]


def verify_empty(connection) -> None:
    """Refuse even an empty version table. Never guess how to resume partial DDL."""
    for table, column in (
        ("tables", "table_schema"), ("routines", "routine_schema"),
        ("events", "event_schema"), ("triggers", "trigger_schema")
    ):
        if connection.scalar(text(
            f"SELECT COUNT(*) FROM information_schema.{table} WHERE {column}=DATABASE()"
        )):
            raise RuntimeError("Existing objects require manual inspection")


def run(action: str) -> None:
    """Use only the dedicated application migrator on the reviewed local endpoint."""
    if action not in {"inspect", "apply", "check"}:
        raise ValueError("Unexpected operation")
    cfg = Config(str(ROOT / "alembic.ini"), cmd_opts=argparse.Namespace(x=["target=" + TARGET]))
    if ScriptDirectory.from_config(cfg).get_heads() != [REVISION]:
        raise RuntimeError("Review the changed revision chain")
    if not sys.stdin.isatty():
        raise RuntimeError("Use an interactive terminal")
    user = "pcappddl"
    secret = getpass("Application migration account: ")
    if not secret:
        raise ValueError("Empty input")
    url = URL.create("mysql+pymysql", username=user, password=secret, host="127.0.0.1",
                     port=3306, database=TARGET, query={"charset": "utf8mb4"})
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    with engine.connect() as connection:
        actual = connection.execute(text(
            "SELECT DATABASE(), SUBSTRING_INDEX(CURRENT_USER(), '@', 1), @@port, "
            "@@foreign_key_checks, @@innodb_page_size, LOWER(@@innodb_default_row_format), "
            "@@character_set_database, @@collation_database, VERSION() LIKE '8.0.%'"
        )).one()
        if tuple(actual) != (TARGET, user, 3306, 1, 16384, "dynamic", "utf8mb4", "utf8mb4_0900_ai_ci", 1):
            raise RuntimeError("Unexpected database or server defaults")
        if action != "check":
            verify_empty(connection)
            print("Verified empty local pantry_chef using the migration account.")
    if action == "inspect":
        return
    if action == "apply" and input("Type apply pantry_chef 0001_recipes: ") != "apply pantry_chef 0001_recipes":
        raise RuntimeError("Confirmation mismatch")

    os.environ.update(MIGRATION_DB_HOST=url.host, MIGRATION_DB_PORT=str(url.port),
                      MIGRATION_DB_USER=user, MIGRATION_DB_PASSWORD=secret, MIGRATION_DB_NAME=TARGET)
    try:
        if action == "apply":
            command.upgrade(cfg, REVISION)
        command.current(cfg, check_heads=True)
        command.check(cfg)
    finally:
        os.environ.pop("MIGRATION_DB_PASSWORD", None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "apply", "check"))
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    try:
        run(parser.parse_args().action)
    except Exception as error:
        raise SystemExit(f"Stopped ({type(error).__name__}). Inspect the schema before retrying.") from None
