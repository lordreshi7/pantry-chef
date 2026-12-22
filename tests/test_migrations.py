"""Compare Alembic's offline MySQL statements with the declarative schema."""

import re
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.dialects.mysql import dialect
from sqlalchemy.schema import CreateIndex, CreateTable

from app.models import Base


ROOT = Path(__file__).resolve().parents[1]


def _render(reverse: bool = False) -> list[str]:
    output = StringIO()
    config = Config(str(ROOT / "alembic.ini"), output_buffer=output)
    with patch("sqlalchemy.create_engine", side_effect=AssertionError):
        if reverse:
            command.downgrade(config, "head:base", sql=True)
        else:
            command.upgrade(config, "head", sql=True)
    sql = re.sub(r"(?m)^--.*$", "", output.getvalue())
    return [stmt.strip() for stmt in sql.split(";") if stmt.strip()]


def _definition(sql: str) -> tuple[str, ...]:
    #Constraint and table-option order can vary across Python processes.
    head, body = sql.split("(\n", 1)
    fields, options = body.rsplit("\n)", 1)
    return (head, *sorted(line.strip().rstrip(",") for line in fields.splitlines()),
            *sorted(options.split()))


def test_upgrade_matches_models() -> None:
    statements = _render()
    version = statements.pop(0)
    assert version.startswith("CREATE TABLE alembic_version (")
    assert "version_num VARCHAR(32) NOT NULL" in version
    assert "PRIMARY KEY (version_num)" in version
    assert statements.pop() == "INSERT INTO alembic_version (version_num) VALUES ('0001_recipes')"
    tables = Base.metadata.sorted_tables
    expected = []
    for table in tables:
        expected.append(_definition(str(CreateTable(table).compile(dialect=dialect())).strip()))
        for index in table.indexes:
            expected.append((str(CreateIndex(index).compile(dialect=dialect())),))
    actual = [_definition(s) if s.startswith("CREATE TABLE") else (s,) for s in statements]
    assert actual == expected
    assert len(tables) == 10
    assert len(actual) == 13
    assert sum(s.count("FOREIGN KEY") for s in statements) == 9
    assert sum(s.count("AUTO_INCREMENT") for s in statements) == 5
    for stmt in statements:
        if "AUTO_INCREMENT" in stmt:
            assert "\n    id BIGINT NOT NULL AUTO_INCREMENT," in stmt


def test_reverse_order_and_version_cleanup() -> None:
    down = _render(reverse=True)
    assert down.pop() == "DELETE FROM alembic_version WHERE alembic_version.version_num = '0001_recipes'"
    assert down == [f"DROP TABLE {t.name}" for t in reversed(Base.metadata.sorted_tables)]


def test_mysql_index_budget() -> None:
    #Target InnoDB DYNAMIC with 16 KiB pages and utf8mb4.
    from sqlalchemy import BigInteger, Integer, String, UniqueConstraint

    widths = []
    for table in Base.metadata.tables.values():
        keys = [table.primary_key, *table.indexes]
        keys.extend(c for c in table.constraints if isinstance(c, UniqueConstraint))
        for key in keys:
            size = 0
            for col in key.columns:
                if isinstance(col.type, String):
                    size += col.type.length * 4
                else:
                    assert isinstance(col.type, Integer)
                    size += 8 if isinstance(col.type, BigInteger) else 4
            widths.append(size)
    assert max(widths) == 1028 < 3072


def test_online_requires_separate_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MIGRATION_DB_USER", raising=False)
    config = Config(str(ROOT / "alembic.ini"))
    with patch("sqlalchemy.create_engine", side_effect=AssertionError):
        with pytest.raises(RuntimeError, match="Missing migration setting"):
            command.current(config)
        monkeypatch.setenv("MIGRATION_DB_USER", "root")
        with pytest.raises(RuntimeError, match="separate non-root"):
            command.current(config)


def test_rehearsal_rejects_application_database(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import rehearse_mysql

    monkeypatch.setattr("sys.argv", ["rehearse_mysql", "downgrade", "--target", "pantry_chef"])
    with patch.object(rehearse_mysql, "migrate", side_effect=AssertionError):
        with pytest.raises(SystemExit) as result:
            rehearse_mysql.main()
    assert result.value.code == 2


def test_target_guard_precedes_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    from argparse import Namespace

    monkeypatch.setenv("MIGRATION_DB_USER", "test_migration")
    monkeypatch.setenv("DB_USER", "test_runtime")
    monkeypatch.setenv("MIGRATION_DB_NAME", "pc1cverify")
    config = Config(str(ROOT / "alembic.ini"), cmd_opts=Namespace(x=["target=wrong"]))
    with patch("sqlalchemy.create_engine", side_effect=AssertionError):
        with pytest.raises(RuntimeError, match="target"):
            command.current(config)
