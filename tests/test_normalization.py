import pytest
from pydantic import ValidationError

from app.normalization import aggregate_pantry, canonical_name, convert_quantity, normalize_unit
from app.schemas import PantryItem


@pytest.mark.parametrize("original, expected", [
    ("  GrEeN   OnionS  ", "green onion"), ("Eggs", "egg"),
    ("canned garbanzo beans", "canned chickpeas"), ("Capsicum", "bell pepper"),
    ("Fresh coriander", "cilantro"), ("plain yoghurt", "plain yogurt")
])
def test_aliases(original, expected):
    assert canonical_name(original) == expected


@pytest.mark.parametrize("a,b", [
    ("cumin", "cumin seeds"), ("cooked rice", "basmati rice"),
    ("oil", "olive oil"), ("onion", "green onion"), ("tomato", "crushed tomatoes"),
    ("corn tortillas", "wheat tortillas"), ("garlic", "garlic powder")
])
def test_distinct_names(a, b):
    assert canonical_name(a) != canonical_name(b)


@pytest.mark.parametrize("quantity, source, target, expected", [
    (0.25, "kg", "grams", 250), (500, "mg", "g", 0.5), (1, "L", "ml", 1000),
    (1, "tablespoon", "tsp", 3), (1, "cup", "ml", 240), (1, "dozen", "pieces", 12),
    (3, "cloves", "clove", 3), (1, "stalks", "stalk", 1)
])
def test_compatible_conversion(quantity, source, target, expected):
    assert convert_quantity(quantity, source, target) == pytest.approx(expected)


@pytest.mark.parametrize("a,b", [("g", "ml"), ("piece", "g"), ("clove", "count"),
                                  ("slice", "stalk"), ("pinch", "pinch")])
def test_refuse_unsupported_conversions(a, b):
    with pytest.raises(ValueError):
        convert_quantity(1, a, b)


@pytest.mark.parametrize("value", [-1, 0, float("nan"), float("inf")])
def test_invalid_quantity(value):
    with pytest.raises(ValueError):
        convert_quantity(value, "g", "g")


def test_stock_preserves_raw_lines_and_distinct_dimensions():
    items = [PantryItem(name=" Tomatoes ", quantity=1, unit="kg"),
             PantryItem(name="tomato", quantity=25, unit="g"),
             PantryItem(name="tomato", quantity=2, unit="pieces"),
             PantryItem(name="tomato", unit="g")]
    value = aggregate_pantry(items)["tomato"]
    assert value.totals == {"g": 1025, "count": 2}
    assert value.uncertain == {"g"}
    assert value.originals == items and value.originals[0] is not items[0]
    assert normalize_unit(None) is None
    with pytest.raises(ValidationError):
        PantryItem(name="onion", quantity=-1, unit="count")
