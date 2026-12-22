"""Convert between validated recipes and in-memory SQLAlchemy graphs."""

from hashlib import sha256
from json import dumps
from operator import attrgetter

from app import models, schemas


#========================
#Source and vocabulary identity
#========================

def source_identity(source: schemas.Source) -> str:
    """Prefer exact URLs. Legacy local files only provide a source name."""
    locator = ("url", source.source_url) if source.source_url else ("name", source.source_name)
    key = dumps([source.source_type, *locator], ensure_ascii=False)
    return sha256(key.encode("utf-8")).hexdigest()


class RecipeMapper:
    """Share transient sources and vocabulary within one import batch."""

    def __init__(self) -> None:
        self.sources: dict[str, models.Source] = {}
        self.ingredients: dict[str, models.Ingredient] = {}
        self.equipment: dict[str, models.Equipment] = {}
        self.allergens: dict[str, models.Allergen] = {}

    def _source(self, source: schemas.Source) -> models.Source:
        key = source_identity(source)
        values = source.model_dump(exclude={"page_number"})
        if key not in self.sources:
            self.sources[key] = models.Source(identity=key, **values)
        row = self.sources[key]
        if any(getattr(row, field) != value for field, value in values.items()):
            raise ValueError("Conflicting metadata for the same source identity")
        return row

    @staticmethod
    def _item[T: models.NamedItem](items: dict[str, T], model: type[T], name: str) -> T:
        #Keep alias matching out of persistence and preserve the original line text.
        key = " ".join(name.split()).casefold()
        if key not in items:
            items[key] = model(canonical_name=key)
        return items[key]

    def to_orm(
        self, recipe: schemas.Recipe, *, allergen_absence_confirmed: bool = False
    ) -> models.Recipe:
        """Build a new graph without allocating a database ID or opening a session."""
        if allergen_absence_confirmed and recipe.allergens:
            raise ValueError("Declared allergens conflict with confirmed absence")

        return models.Recipe(
            source=self._source(recipe.source),
            external_recipe_id=recipe.id,
            name=recipe.name,
            cuisine=recipe.cuisine,
            servings=recipe.servings,
            prep_time_mins=recipe.prep_time_mins,
            cook_time_mins=recipe.cook_time_mins,
            difficulty=recipe.difficulty,
            dietary_classification=recipe.dietary_classification,
            allergen_absence_confirmed=allergen_absence_confirmed,
            pages=[
                models.RecipeSourcePage(position=i, page_number=page)
                for i, page in enumerate(recipe.source.page_number)
            ],
            ingredients=[
                models.RecipeIngredient(
                    position=i,
                    ingredient=self._item(self.ingredients, models.Ingredient, item.name),
                    raw_name=item.name,
                    **item.model_dump(exclude={"name"})
                )
                for i, item in enumerate(recipe.ingredients)
            ],
            steps=[
                models.RecipeStep(position=i, **step.model_dump())
                for i, step in enumerate(recipe.steps)
            ],
            equipment=[
                models.RecipeEquipment(
                    position=i,
                    equipment=self._item(self.equipment, models.Equipment, item.name),
                    raw_name=item.name,
                    **item.model_dump(exclude={"name"})
                )
                for i, item in enumerate(recipe.equipment)
            ],
            allergens=[
                models.RecipeAllergen(
                    position=i,
                    allergen=self._item(self.allergens, models.Allergen, name),
                    raw_name=name
                )
                for i, name in enumerate(recipe.allergens)
            ]
        )


#========================
#Legacy recipe projection
#========================

def _ordered[T: models.RecipeLine](lines: list[T]) -> list[T]:
    #Transient collections may arrive out of order before a database reload.
    return sorted(lines, key=attrgetter("position"))


def to_pydantic(row: models.Recipe) -> schemas.Recipe:
    """Rebuild the original JSON contract. Read confirmation separately on the row."""
    return schemas.Recipe(
        id=row.external_recipe_id,
        name=row.name,
        cuisine=row.cuisine,
        servings=row.servings,
        prep_time_mins=row.prep_time_mins,
        cook_time_mins=row.cook_time_mins,
        difficulty=row.difficulty,
        dietary_classification=row.dietary_classification,
        source=schemas.Source(
            source_name=row.source.source_name,
            source_type=row.source.source_type,
            source_url=row.source.source_url,
            page_number=[page.page_number for page in _ordered(row.pages)]
        ),
        ingredients=[
            schemas.Ingredient(
                name=line.raw_name, quantity=line.quantity, unit=line.unit,
                optional=line.optional, preparation=line.preparation, size=line.size
            )
            for line in _ordered(row.ingredients)
        ],
        steps=[
            schemas.Step(
                step_number=step.step_number, instruction=step.instruction,
                duration_mins=step.duration_mins
            )
            for step in _ordered(row.steps)
        ],
        equipment=[
            schemas.Equipment(
                name=item.raw_name, size_relative=item.size_relative,
                size_abs=item.size_abs, material=item.material
            )
            for item in _ordered(row.equipment)
        ],
        allergens=[line.raw_name for line in _ordered(row.allergens)]
    )
