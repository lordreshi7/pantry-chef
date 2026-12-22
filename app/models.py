"""Relational recipe records. Importing this module only defines metadata."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import BigInteger, Double, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


#========================
#Source and recipe identity
#========================

class RecipeTable(Base):
    __abstract__ = True
    __table_args__ = {"mysql_charset": "utf8mb4", "mysql_engine": "InnoDB"}


class Source(RecipeTable):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    identity: Mapped[str] = mapped_column(String(64), unique=True)
    source_type: Mapped[str] = mapped_column(Text)
    source_name: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    recipes: Mapped[list[Recipe]] = relationship(back_populates="source")


class Recipe(RecipeTable):
    __tablename__ = "recipes"
    __table_args__ = (
        UniqueConstraint("source_id", "external_recipe_id", name="uq_recipe_source_external"),
        RecipeTable.__table_args__,
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    source: Mapped[Source] = relationship(back_populates="recipes")
    external_recipe_id: Mapped[str] = mapped_column(String(255, collation="utf8mb4_bin"))
    name: Mapped[str] = mapped_column(Text)
    cuisine: Mapped[str | None] = mapped_column(Text)
    servings: Mapped[int | None]
    prep_time_mins: Mapped[int | None]
    cook_time_mins: Mapped[int | None]
    difficulty: Mapped[str | None] = mapped_column(Text)
    dietary_classification: Mapped[str | None] = mapped_column(Text)
    allergen_absence_confirmed: Mapped[bool] = mapped_column(default=False)

    pages: Mapped[list[RecipeSourcePage]] = relationship(
        order_by="RecipeSourcePage.position", cascade="all, delete-orphan"
    )
    ingredients: Mapped[list[RecipeIngredient]] = relationship(
        order_by="RecipeIngredient.position", cascade="all, delete-orphan"
    )
    steps: Mapped[list[RecipeStep]] = relationship(
        order_by="RecipeStep.position", cascade="all, delete-orphan"
    )
    equipment: Mapped[list[RecipeEquipment]] = relationship(
        order_by="RecipeEquipment.position", cascade="all, delete-orphan"
    )
    allergens: Mapped[list[RecipeAllergen]] = relationship(
        order_by="RecipeAllergen.position", cascade="all, delete-orphan"
    )

    @property
    def allergen_status(self) -> Literal["declared", "confirmed_absent", "unknown"]:
        """A declaration takes precedence over any conflicting absence flag."""
        if self.allergens:
            return "declared"
        return "confirmed_absent" if self.allergen_absence_confirmed else "unknown"


#========================
#Shared vocabulary
#========================

class NamedItem:
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    canonical_name: Mapped[str] = mapped_column(
        String(255, collation="utf8mb4_bin"), unique=True
    )


class Ingredient(NamedItem, RecipeTable):
    __tablename__ = "ingredients"


class Equipment(NamedItem, RecipeTable):
    __tablename__ = "equipment"


class Allergen(NamedItem, RecipeTable):
    __tablename__ = "allergens"


#========================
#Ordered recipe details
#========================

class RecipeLine:
    #Position preserves repeated entries independently of their displayed values.
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)


class RecipeSourcePage(RecipeLine, RecipeTable):
    __tablename__ = "recipe_source_pages"

    page_number: Mapped[int]


class RecipeStep(RecipeLine, RecipeTable):
    __tablename__ = "recipe_steps"

    step_number: Mapped[int]
    instruction: Mapped[str] = mapped_column(Text)
    duration_mins: Mapped[int | None]


class RecipeIngredient(RecipeLine, RecipeTable):
    __tablename__ = "recipe_ingredients"

    ingredient_id: Mapped[int] = mapped_column(ForeignKey("ingredients.id"), index=True)
    ingredient: Mapped[Ingredient] = relationship()
    raw_name: Mapped[str] = mapped_column(Text)
    quantity: Mapped[float | None] = mapped_column(Double)
    unit: Mapped[str | None] = mapped_column(Text)
    optional: Mapped[bool]
    preparation: Mapped[str | None] = mapped_column(Text)
    size: Mapped[str | None] = mapped_column(Text)


class RecipeEquipment(RecipeLine, RecipeTable):
    __tablename__ = "recipe_equipment"

    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    equipment: Mapped[Equipment] = relationship()
    raw_name: Mapped[str] = mapped_column(Text)
    size_relative: Mapped[str | None] = mapped_column(Text)
    size_abs: Mapped[str | None] = mapped_column(Text)
    material: Mapped[str | None] = mapped_column(Text)


class RecipeAllergen(RecipeLine, RecipeTable):
    __tablename__ = "recipe_allergens"

    allergen_id: Mapped[int] = mapped_column(ForeignKey("allergens.id"), index=True)
    allergen: Mapped[Allergen] = relationship()
    raw_name: Mapped[str] = mapped_column(Text)
