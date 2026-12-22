"""Manual, opt-in rehearsal on a dedicated local schema only. Never run in CI."""

import argparse
from getpass import getpass
import os
import sys
from uuid import uuid4

from sqlalchemy import URL, create_engine, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker


TARGET = "pc1cverify"


def migrate(action: str) -> None:
    """Invoke Alembic in this process only, using a separate interactive login."""
    from alembic import command
    from alembic.config import Config

    os.environ.update(
        MIGRATION_DB_HOST="127.0.0.1", MIGRATION_DB_PORT="3306",
        MIGRATION_DB_NAME=TARGET, MIGRATION_DB_USER="pc1cddl",
        MIGRATION_DB_PASSWORD=getpass("Migration account: ")
    )
    config = Config("alembic.ini", cmd_opts=argparse.Namespace(x=["target=" + TARGET]))
    try:
        if action == "upgrade":
            command.upgrade(config, "head")
        elif action == "downgrade":
            command.downgrade(config, "base")
        else:
            command.current(config, check_heads=True)
            command.check(config)
    finally:
        os.environ.pop("MIGRATION_DB_PASSWORD", None)


#========================
#Restricted runtime checks
#========================

def exercise(factory: sessionmaker) -> None:
    """Use synthetic data, two independent connections and actual server constraints."""
    from app import models
    from app.recipe_repository import RecipeRepository
    from app.schemas import Equipment, Ingredient, Recipe, Source, Step

    fixture = Recipe(
        id="Probe", name="Original",
        source=Source(source_type="pdf", source_name=uuid4().hex, page_number=[4, 2]),
        ingredients=[Ingredient(name="Probe milk", quantity=0.123456789012345)],
        equipment=[Equipment(name="Probe pot")], allergens=["Probe milk"],
        steps=[Step(step_number=1, instruction="Stir")]
    )
    with factory.begin() as session:
        assert session.scalar(text("SELECT DATABASE()")) == TARGET
        assert session.scalar(text("SELECT SUBSTRING_INDEX(CURRENT_USER(), '@', 1)")) == "pc1capp"
        repo = RecipeRepository(session)
        key = repo.insert(fixture)
        other = repo.insert(fixture.model_copy(update={"id": "probe"}))
        assert key != other
    with factory.begin() as session:
        repo = RecipeRepository(session)
        assert repo.get_by_id(key) == fixture
        assert repo.upsert(fixture) == key
        source_id = session.get(models.Recipe, key).source_id

    #Bypass the repository precheck to exercise a real unique constraint.
    try:
        with factory.begin() as session:
            session.add(models.Recipe(source_id=source_id, external_recipe_id=fixture.id,
                                      name="Duplicate", allergen_absence_confirmed=False))
            session.flush()
    except IntegrityError as error:
        assert error.orig.args[0] == 1062
    else:
        raise AssertionError("Duplicate accepted")

    changed = fixture.model_copy(update={"name": "Updated"})
    with factory() as session:
        RecipeRepository(session).update(key, changed)
        session.rollback()
    with factory.begin() as owner:
        repo = RecipeRepository(owner)
        assert repo.get_by_id(key) == fixture
        repo.update(key, changed)
        try:
            with factory.begin() as contender:
                contender.execute(text("SET SESSION innodb_lock_wait_timeout = 2"))
                RecipeRepository(contender).update(key, fixture)
        except OperationalError as error:
            assert error.orig.args[0] == 1205
        else:
            raise AssertionError("Concurrent writer was not blocked")

    with factory.begin() as session:
        repo = RecipeRepository(session)
        assert repo.get_stored_by_id(key).recipe == changed
        assert repo.delete(key)
    with factory.begin() as session:
        repo = RecipeRepository(session)
        assert repo.get_by_id(key) is None
        for line in (models.RecipeIngredient, models.RecipeEquipment, models.RecipeAllergen,
                     models.RecipeStep, models.RecipeSourcePage):
            assert session.scalar(select(func.count()).select_from(line).where(line.recipe_id == key)) == 0
        assert repo.get_by_id(other).ingredients == fixture.ingredients
        assert repo.delete(other)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["upgrade", "check", "crud", "downgrade"])
    parser.add_argument("--target", required=True, choices=[TARGET])
    args = parser.parse_args()
    if not __debug__ or not sys.stdin.isatty():
        parser.error("An interactive terminal with assertions enabled is required")
    if input(f"Type {args.action} {TARGET} to proceed: ") != f"{args.action} {TARGET}":
        parser.error("Target confirmation failed")
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    if args.action == "crud":
        url = URL.create("mysql+pymysql", username="pc1capp", password=getpass("Runtime account: "),
                         host="127.0.0.1", port=3306, database=TARGET, query={"charset": "utf8mb4"})
        engine = create_engine(url, hide_parameters=True)
        try:
            exercise(sessionmaker(engine, autoflush=False))
        finally:
            engine.dispose()
    else:
        migrate(args.action)
    print("Rehearsal step completed.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        #Avoid dumping server diagnostics, query parameters or connection URLs.
        raise SystemExit(f"Stopped: {type(error).__name__}. Review the isolated schema.") from None
