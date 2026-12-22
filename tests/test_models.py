import subprocess
import sys
from pathlib import Path

from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateIndex, CreateTable

from app import models


#========================
#Offline model checks
#========================

def test_model_import_is_lazy() -> None:
    #Use a fresh interpreter so earlier imports cannot hide initialization.
    code = """
from unittest.mock import patch
with patch('sqlalchemy.create_engine', side_effect=AssertionError):
    from app import models, database
    assert database.get_engine.cache_info().misses == 0
    assert database.get_session_factory.cache_info().misses == 0
"""
    subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        check=True
    )


def test_mysql_metadata_compiles_offline() -> None:
    #Compile SQL strings only. No engine, connection or execution.
    dialect = mysql.dialect()
    tables = models.Base.metadata.sorted_tables
    assert len(tables) == 10
    for table in tables:
        sql = str(CreateTable(table).compile(dialect=dialect))
        assert "utf8mb4" in sql and "InnoDB" in sql
        for index in table.indexes:
            assert str(CreateIndex(index).compile(dialect=dialect))


def test_recipe_keys_and_lookup_indexes() -> None:
    table = models.Recipe.__table__
    assert list(table.primary_key.columns.keys()) == ["id"]
    assert table.c.source_id.references(models.Source.__table__.c.id)
    assert models.Source.__table__.c.identity.unique
    assert [
        list(constraint.columns.keys()) for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    ] == [["source_id", "external_recipe_id"]]

    for line, column, lookup in (
        (models.RecipeIngredient, "ingredient_id", models.Ingredient),
        (models.RecipeEquipment, "equipment_id", models.Equipment),
        (models.RecipeAllergen, "allergen_id", models.Allergen)
    ):
        key = line.__table__.c[column]
        assert key.references(lookup.__table__.c.id) and key.index
        assert lookup.__table__.c.canonical_name.unique


def test_ordered_relationships_have_position_keys() -> None:
    for name in ("pages", "ingredients", "steps", "equipment", "allergens"):
        relation = models.Recipe.__mapper__.relationships[name]
        table = relation.mapper.local_table
        assert list(table.primary_key.columns.keys()) == ["recipe_id", "position"]
        assert table.c.recipe_id.references(models.Recipe.__table__.c.id)
        assert list(relation.order_by) == [table.c.position]
