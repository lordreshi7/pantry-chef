"""Exact culinary names and explicit measurement conventions for matching."""

from dataclasses import dataclass, field
from math import isfinite

from app.schemas import PantryItem


#========================
#Vocabulary from the sample cookbook
#========================

ALIASES = {
    "bay leaves": "bay leaf", "cardamom pods": "cardamom pod",
    "green chillies": "green chilli", "green chili": "green chilli", "green chilies": "green chilli",
    "onions": "onion", "tomatoes": "tomato", "cucumbers": "cucumber",
    "eggs": "egg", "bananas": "banana", "apples": "apple", "avocados": "avocado",
    "carrots": "carrot", "bell peppers": "bell pepper", "capsicum": "bell pepper",
    "scallion": "green onion", "scallions": "green onion", "green onions": "green onion",
    "spring onion": "green onion", "spring onions": "green onion",
    "coriander leaves": "cilantro", "fresh coriander": "cilantro",
    "plain yoghurt": "plain yogurt", "cheddar cheese": "cheddar",
    "red lentil": "red lentils", "canned garbanzo beans": "canned chickpeas",
    "corn tortilla": "corn tortillas", "wheat tortilla": "wheat tortillas",
    "salmon fillet": "salmon fillets", "chilli flakes": "chili flakes",
    "cumin seed": "cumin seeds", "garlic cloves": "garlic", "garlic clove": "garlic"
}


def clean(value: str) -> str:
    return " ".join(value.casefold().split())


def canonical_name(name: str) -> str:
    key = clean(name)
    return ALIASES.get(key, key)


#========================
#Base measures: grams, millilitres and distinct count families
#========================

UNITS = {
    "mg": ("g", 0.001, "milligram milligrams"),
    "g": ("g", 1, "gram grams gm gms"),
    "kg": ("g", 1000, "kilogram kilograms kilo kilos"),
    "ml": ("ml", 1, "milliliter milliliters millilitre millilitres"),
    "l": ("ml", 1000, "liter liters litre litres"),
    "tsp": ("ml", 5, "teaspoon teaspoons tsps"),
    "tbsp": ("ml", 15, "tablespoon tablespoons tbsps"),
    "cup": ("ml", 240, "cups"),
    "count": ("count", 1, "unit units piece pieces pc pcs counts each"),
    "dozen": ("count", 12, "dozens"),
    "slice": ("slice", 1, "slices"),
    "clove": ("clove", 1, "cloves"),
    "stalk": ("stalk", 1, "stalks")
}
UNIT_KEYS = {alias: key for key, (_, _, aliases) in UNITS.items()
             for alias in [key, *aliases.split()]}


def normalize_unit(unit: str | None) -> str | None:
    return UNIT_KEYS.get(clean(unit or ""))


def valid_quantity(value: float | None) -> bool:
    return value is not None and isfinite(value) and value > 0


def convert_quantity(quantity: float, source: str, target: str) -> float:
    """Reject unknown measures, density guesses and incompatible count types."""
    a, b = normalize_unit(source), normalize_unit(target)
    if not a or not b or UNITS[a][0] != UNITS[b][0]:
        raise ValueError("Unsupported or incompatible units")
    if not valid_quantity(quantity):
        raise ValueError("Quantity must be positive and finite")
    result = quantity * (UNITS[a][1] / UNITS[b][1])
    if not valid_quantity(result):
        raise ValueError("Quantity outside supported range")
    return result


@dataclass
class Stock:
    originals: list[PantryItem] = field(default_factory=list)
    totals: dict[str, float] = field(default_factory=dict)
    uncertain: set[str | None] = field(default_factory=set)


def aggregate_pantry(items: list[PantryItem] | None) -> dict[str, Stock]:
    """Keep a snapshot of every named line alongside compatible known totals."""
    pantry = {}
    for item in items or []:
        name = canonical_name(item.name)
        if not name:
            continue
        stock = pantry.setdefault(name, Stock())
        stock.originals.append(item.model_copy(deep=True))
        key = normalize_unit(item.unit)
        base = UNITS[key][0] if key else None
        if not base or not valid_quantity(item.quantity):
            stock.uncertain.add(base)
            continue
        try:
            total = stock.totals.get(base, 0.0) + convert_quantity(item.quantity, key, base)
            if not isfinite(total):
                raise ValueError("Total outside supported range")
            stock.totals[base] = total
        except ValueError:
            stock.uncertain.add(base)
    return pantry
