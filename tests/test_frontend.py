"""Offline verification of the reviewed recipe bundle and Streamlit workflows."""
from hashlib import sha256
from io import BytesIO
import json
from shutil import copytree

from PIL import Image
import pytest
from streamlit.testing.v1 import AppTest

from app import recipe_images as images
from app.agent import RequestSize, TokenUsage, TurnMetrics
from app.kitchen import Kitchen
from app.ui_metrics import summarize
from scripts.migrate_json_to_mysql import DIGEST
from test_agent import make_tools


def test_manifest_and_webp_coverage():
    manifest = json.loads((images.ROOT / "manifest.json").read_bytes())
    assert manifest["source_sha256"] == DIGEST
    assert {r["external_recipe_id"] for r in manifest["recipes"]} == {f"R{i:03}" for i in range(1, 21)}
    hashes = set()
    for r in manifest["recipes"]:
        key = r["external_recipe_id"]
        data, specific = images.illustration(DIGEST, key)
        assert specific == (key not in {"R005", "R017", "R018"})
        expected = r if specific else manifest["placeholder"]
        assert sha256(data).hexdigest() == expected["sha256"]
        with Image.open(BytesIO(data)) as photo:
            assert photo.format == "WEBP" and photo.size == (800, 600)
            photo.load()
        hashes.add(expected["sha256"])
    assert len(hashes) == 18


@pytest.mark.parametrize("source,key", [("f"*64, "R001"), (DIGEST, "R000"), (DIGEST, "../R001")])
def test_source_and_id(source, key):
    assert images.illustration(source, key) == ((images.ROOT / images.NEUTRAL).read_bytes(), False)


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    root = copytree(images.ROOT, tmp_path / "recipes")
    monkeypatch.setattr(images, "ROOT", root)
    return root


@pytest.mark.parametrize("field,value", [
    ("image", "../r001-test.webp"), ("image", "C:/images/r001-test.webp"),
    ("image", "images/r001-test.png"), ("image", "images/r002-dal-tadka.webp"),
    ("source_sha256", "b"*64), ("status", "rejected"), ("illustrative", False)])
def test_untrusted_entry(bundle, monkeypatch, field, value):
    path = bundle / "manifest.json"
    obj = json.loads(path.read_bytes())
    obj["recipes"][0][field] = value
    path.write_text(json.dumps(obj), encoding="utf8")
    #Exercise field validation even after a hypothetical manifest re-pin.
    monkeypatch.setattr(images, "MANIFEST_HASH", sha256(path.read_bytes()).hexdigest())
    assert images.illustration(DIGEST, "R001") == ((bundle / images.NEUTRAL).read_bytes(), False)


@pytest.mark.parametrize("name", ["manifest.json", "images/r001-vegetable-pulao.webp"])
def test_unavailable_asset_and_neutral(bundle, name):
    path = bundle / name
    path.write_bytes(b"invalid")
    assert images.illustration(DIGEST, "R001") == ((bundle / images.NEUTRAL).read_bytes(), False)
    path.unlink()
    assert images.illustration(DIGEST, "R001")[0]
    neutral = bundle / images.NEUTRAL
    neutral.write_bytes(b"invalid")
    assert images.illustration(DIGEST, "R001") == (None, False)
    neutral.unlink()
    assert images.illustration(DIGEST, "R001") == (None, False)


def start():
    return AppTest.from_file("../streamlit_app.py", default_timeout=20).run()


def move(app, view):
    app.segmented_control[0].set_value(view).run()
    assert not app.exception


def press(app, text):
    next(b for b in app.button if b.label == text).click().run()
    assert not app.exception


def test_preserve_search_but_invalidate_results():
    app = start()
    kitchen = Kitchen(make_tools()[0])
    app.session_state["kitchen"] = kitchen
    app.text_input(key="query").set_value("rice")
    app.selectbox(key="ranking").select("Structured")
    app.checkbox(key="cook_now").check()
    press(app, "Find recipes")
    press(app, "View recipe")
    old = kitchen.detail
    assert old
    move(app, "My Profile")
    next(w for w in app.number_input if w.label == "Servings").set_value(3)
    press(app, "Review profile")
    move(app, "Analytics")
    assert kitchen.session.pending_update() and kitchen.session.snapshot().profile.servings is None
    press(app, "Confirm changes")
    move(app, "Discover")
    assert kitchen.session.snapshot().profile.servings == 3
    assert not kitchen.cards and not kitchen.detail and not kitchen.page
    assert not kitchen.tools.dispatch("get_recipe_details", dict(
        reference_id=old.reference_id, internal_id=old.internal_id)).ok
    assert app.text_input(key="query").value == "rice"
    assert app.selectbox(key="ranking").value == "Structured"
    assert app.checkbox(key="cook_now").value
    press(app, "Reset session")
    assert app.text_input(key="query").value == ""
    assert app.selectbox(key="ranking").value == "Hybrid" and not app.checkbox(key="cook_now").value
    move(app, "My Pantry")
    assert any(w.label == "Review addition" for w in app.button)


def test_isolated_navigation_and_rejection():
    a, b = start(), start()
    a.text_input(key="query").set_value("tomato").run()
    move(a, "My Pantry")
    next(w for w in a.text_input if w.label == "Ingredient").set_value("salt")
    press(a, "Review addition")
    move(a, "Assistant")
    assert not a.chat_input
    assert not b.session_state["kitchen"].session.pending_update()
    assert b.text_input(key="query").value == ""
    press(a, "Reject changes")
    assert not a.toggle[0].value
    assert a.session_state["kitchen"].session.snapshot().profile.pantry is None
    move(a, "Discover")
    assert a.text_input(key="query").value == "tomato"


def test_rejected_native_calls_and_missing_metadata():
    request = RequestSize(serialized_bytes=1, estimated_input_tokens=1, reserved_output_tokens=1,
                          history_included=False, provider_format=True, native_calls=2, latency_ms=9,
                          usage=TokenUsage(10, 3, None, 14))
    m = TurnMetrics(requests=[request], tool_calls=1, rejected_tool_calls=2)
    event = dict(metrics=m, attempts=1, ms=12)
    result = summarize([event, dict(internal=1, ms=4, mode="structured", fallback=True)])
    assert result["dispatched"] == 1 and result["native"] == 2 and result["internal"] is None
    assert result["model_ms"] == 9 and result["tool_ms"] == 4 and result["fallback"]
    assert result["totals"]["thinking"] is None and result["rows"][0]["residual"] == 1
    missing = summarize([dict(event, attempts=2)])
    assert missing["native"] is None and missing["model_ms"] is None
    assert missing["totals"]["prompt"] is None and missing["estimate"] is None


def test_unreported_response_vs_observed_zero():
    r = RequestSize(serialized_bytes=10, estimated_input_tokens=3, reserved_output_tokens=1,
                    history_included=False, provider_format=True)
    m = TurnMetrics(requests=[r], tool_calls=1, successful_tool_calls=1)
    event = dict(metrics=m, attempts=1, ms=10)
    data = summarize([event])
    assert data["dispatched"] == 1
    assert data["native"] is data["internal"] is data["model_ms"] is data["tool_ms"] is None
    m.requests[0].native_calls = 0
    m.requests[0].latency_ms = 6
    m.tool_latency_ms = 2
    data = summarize([event])
    assert (data["native"], data["internal"], data["model_ms"], data["tool_ms"]) == (0, 1, 6, 2)
