import json
from unittest.mock import Mock

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from app import youtube as yt
from app.schemas import UserProfile

ID = "aBCd-123_XY"
URL = "https://www.youtube.com/watch?v=" + ID
RECIPE = dict(title="Soup", cuisine=None, servings=2, prep_time_mins=None, cook_time_mins=15,
              difficulty=None, dietary_classification="vegetarian", allergens=[], equipment=["Pot"],
              ingredients=[dict(name="milk", quantity=.5, unit="l"), dict(name="salt", quantity=None, unit=None),
                           dict(name="oil", quantity=1, unit="tbsp"), dict(name="rice", quantity=1, unit="kg")],
              steps=["Stir."], uncertainties=[])


@pytest.mark.parametrize("path", ["youtube.com/watch?v=", "www.youtube.com/watch?v=", "m.youtube.com/watch?v=",
                                  "youtu.be/", "youtube.com/shorts/", "www.youtube.com/shorts/"])
def test_url(path):
    assert yt.canonical_url("https://" + path + ID + ("&" if "?" in path else "?") + "si=abc") == URL


@pytest.mark.parametrize("url", ["http://youtu.be/"+ID, "https://youtu.be:8443/"+ID,
                                 "https://x@youtu.be/"+ID, URL+"&v="+ID, URL+"x", URL[:-1], URL+"\n",
                                 "https://youtu.be.evil/"+ID, "https://www.youtube.com/embed/"+ID,
                                 "https://youtu.be/"+ID+"/", "https://youtube.com/watch?list="+ID])
def test_invalid(url):
    with pytest.raises(ValueError):
        yt.canonical_url(url)


@pytest.fixture
def sdk(monkeypatch):
    monkeypatch.setattr(yt.config, "GEMINI_API_KEY", "synthetic")
    monkeypatch.setattr(yt.config, "GEMINI_MODEL", yt.MODEL)
    send = Mock()

    def respond(client, request, *args, **kwargs):
        data = send(json.loads(request.content))
        if isinstance(data, int):
            return httpx.Response(data, request=request, json={"error":{"code":data, "message":"test"}})
        return httpx.Response(200, request=request, json={"usageMetadata":{"promptTokenCount":123},
            "candidates":[{"content":{"role":"model","parts":[{"text":json.dumps(data)}]}, "finishReason":"STOP"}]})
    monkeypatch.setattr(httpx.Client, "send", respond)
    send.return_value = dict(status="success", recipe=RECIPE)
    return send


def test_match(sdk):
    result = yt.extract(URL)
    assert result.status == "partial" and result.usage.thinking is None and result.usage.prompt == 123
    assert sdk.call_count == 1
    body = sdk.call_args.args[0]
    part = body["contents"][0]["parts"][0]
    assert part["fileData"]["file_uri"] == URL and part["videoMetadata"]["end_offset"] == "600s"
    assert "tools" not in body and body["generationConfig"]["maxOutputTokens"] == 4096
    profile = UserProfile(servings=4, allergies=["milk"], dietary_preference=["vegan"], pantry=[
        dict(name="milk", quantity=600, unit="ml"), dict(name="rice", quantity=2000, unit="g"),
        dict(name="salt", quantity=5, unit="g")])
    lines, checks = result.draft.compare(URL, profile)
    assert [x.status for x in lines] == ["insufficient","unknown","missing","available"]
    assert lines[0].shortfall == 400
    assert {c.name for c in checks if c.blocks} == {"diet","allergens"}
    profile.servings = 2
    profile.allergies = ["peanut"]
    lines, checks = result.draft.compare(URL, profile)
    assert lines[0].status == "available" and checks[0].blocks and checks[0].status == "unknown"


@pytest.mark.parametrize("data,status", [(dict(status="non_recipe", recipe=None),"non_recipe"),
    (dict(status="unsupported", recipe=None),"unsupported"), (dict(status="success", recipe=None),"invalid"),
    (dict(status="success", recipe=dict(RECIPE, servings=-1)),"invalid"), (404,"unavailable"),
    (429,"quota"), (503,"provider"), (httpx.ReadTimeout("test"),"timeout")])
def test_outcomes(sdk, data, status):
    if isinstance(data, Exception):
        sdk.side_effect = data
    else:
        sdk.return_value = data
    result = yt.extract(URL)
    assert result.status == status and result.draft is None and sdk.call_count == 1


def test_workspace(sdk):
    app = AppTest.from_file("../streamlit_app.py", default_timeout=15).run()
    app.segmented_control[0].set_value("YouTube Recipes").run()
    app.text_input(key="video_url").set_value(URL)
    next(b for b in app.button if b.label == "Extract recipe").click().run()
    app.run()
    k = app.session_state["kitchen"]
    assert not app.exception and k.video.draft.title == "Soup" and sdk.call_count == 1
    other = AppTest.from_file("../streamlit_app.py").run().session_state["kitchen"]
    assert not other.video and not other.video_events
    next(b for b in app.button if b.label == "Clear recipe").click().run()
    assert not k.video and len(k.video_events) == 1 and sdk.call_count == 1

@pytest.mark.parametrize("link,video", [
    ("https://www.youtube.com/watch?v=bUounn_Bmy4", "bUounn_Bmy4"),
    ("https://www.youtube.com/shorts/76XRPY3NR0E", "76XRPY3NR0E")])
def test_hosted_video_payload(sdk, link, video):
    result = yt.extract(link)
    assert result.draft.ingredients[1].quantity is None and result.status == "partial"
    assert sdk.call_count == 1
    body = sdk.call_args.args[0]
    part = body["contents"][0]["parts"][0]
    assert part["fileData"]["file_uri"] == "https://www.youtube.com/watch?v="+video
    assert part["videoMetadata"] == {"start_offset":"0s", "end_offset":"600s"}
    schema = body["generationConfig"]["responseJsonSchema"]
    assert "maxItems" not in json.dumps(schema) and "title" in schema["$defs"]["Draft"]["properties"]


@pytest.mark.parametrize("data,status", [(400,"request_rejected"), (403,"access_denied"),
    (dict(status="insufficient", recipe=None),"insufficient"),
    (dict(status="multiple_recipes", recipe=None),"multiple_recipes"),
    (dict(status="partial", recipe=dict(RECIPE, ingredients=[])), "invalid")])
def test_distinct_errors(sdk, data, status):
    sdk.return_value = data
    assert yt.extract(URL).status == status and sdk.call_count == 1

@pytest.mark.parametrize("name,unit,key,size", [
    ("Tomatoes",None,"tomato",None), ("Cardamom pods",None,"cardamom pod",None),
    ("Bay leaf",None,"bay leaf",None), ("Green chilli",None,"green chilli",None),
    ("Onions (medium sized)",None,"onion","medium sized"),
    ("Onions","medium sized","onion","medium sized"), ("medium onions",None,"onion","medium"),
])
def test_countable_video_items(name,unit,key,size):
    draft = yt.Draft(**dict(RECIPE, ingredients=[dict(name=name,quantity=3,unit=unit)]))
    before = draft.model_dump()
    profile = UserProfile(servings=4, pantry=[dict(name=key,quantity=5,unit="count")])
    lines, _ = draft.compare(URL,profile)
    line = lines[0]
    assert line.required == 6 and line.unit == "count" and line.shortfall == 1
    assert line.status == "insufficient" and line.requirements[0].size == size
    assert draft.model_dump() == before


@pytest.mark.parametrize("name,quantity,unit", [
    ("garlic",8,None), ("garlic",8,"count"), ("onions",None,None),
    ("tomato",4,"cm"), ("tomato",.5,None), ("rice",3,None)])
def test_unknown_quantity_and_absence_are_independent(name,quantity,unit):
    draft = yt.Draft(**dict(RECIPE,ingredients=[dict(name=name,quantity=quantity,unit=unit)]))
    lines,_ = draft.compare(URL,UserProfile())
    assert lines[0].absent and lines[0].required_unknown and lines[0].shortfall is None
    lines,_ = draft.compare(URL,UserProfile(pantry=[dict(name=name, quantity=10, unit="count")]))
    assert not lines[0].absent and lines[0].required_unknown and lines[0].status == "unknown"


def test_explicit_cloves_keep_their_own_unit():
    line = yt.Line(name="garlic cloves",quantity=8,unit=None)
    assert line.ingredient().unit == "clove" and line.unit is None
