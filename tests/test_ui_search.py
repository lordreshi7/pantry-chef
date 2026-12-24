"""Offline coverage of disposable UI retrieval with a real filesystem."""
from contextlib import nullcontext
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from app import ui_services
from app.kitchen import Kitchen
from app.session import ChefSession
from app.tools import ToolDispatcher
from app.vector_store import IndexUnavailable
from test_agent import make_tools


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    marker = tmp_path / "chroma.sqlite3"
    marker.write_bytes(b"original")
    monkeypatch.setattr(ui_services, "ROOT", tmp_path)
    yield marker
    assert marker.read_bytes() == b"original"


def test_disposable_path(snapshot, monkeypatch):
    def load(source, *, path):
        assert isinstance(path, Path)
        assert path != snapshot.parent
        marker = path / snapshot.name
        assert marker.read_bytes() == b"original"
        marker.write_bytes(b"temporary")
        return Mock()

    monkeypatch.setattr(ui_services, "open_index", load)
    service = ui_services.LocalSearch()
    service.search([], "rice", {})
    service.close()


def kitchen():
    tools, repo = make_tools()
    k = Kitchen()
    session = ChefSession(k.search_service.source, tools.session.snapshot().profile)
    k.session = session
    k.tools = ToolDispatcher(session, lambda: nullcontext(repo), k.search_service.rank)
    return k


def test_modes_reuse_and_reset(snapshot, monkeypatch):
    index = Mock()
    index.search.return_value = {1: 0.8}
    loader = Mock(return_value=index)
    monkeypatch.setattr(ui_services, "open_index", loader)
    k = kitchen()
    k.discover("rice", "structured", False)
    loader.assert_not_called()
    app = AppTest.from_file("../streamlit_app.py", default_timeout=15).run()
    app.session_state["kitchen"] = k
    for mode in ("semantic", "hybrid", "semantic"):
        app.selectbox(key="ranking").select(mode.title())
        app.text_input(key="query").set_value("rice")
        next(b for b in app.button if b.label == "Find recipes").click().run()
        assert not app.exception
        assert k.page.effective_mode == mode and not k.page.fallback_reason
        assert k.cards[0][0].external_id == "R001"
        app.run()
    loader.assert_called_once()
    assert index.search.call_count == 3
    path = loader.call_args.kwargs["path"]
    close_order = []
    index.close.side_effect = lambda: close_order.append(path.is_dir())
    next(b for b in app.button if b.label == "Reset session").click().run()
    assert not app.exception
    index.close.assert_called_once()
    assert close_order == [True]
    assert not path.exists() and k.search_service.index is None


def test_client_released_if_collection_open_fails(snapshot, monkeypatch):
    chroma = Mock()
    client = chroma.PersistentClient.return_value
    client.get_collection.side_effect = IndexUnavailable("collection missing")
    monkeypatch.setitem(sys.modules, "chromadb", chroma)
    monkeypatch.setitem(sys.modules, "chromadb.config", chroma.config)
    service = ui_services.LocalSearch()
    with pytest.raises(IndexUnavailable):
        service.search([], "rice", {})
    client.close.assert_called_once()
    assert service.index is service.sandbox is None
    assert not Path(chroma.PersistentClient.call_args.kwargs["path"]).exists()


def test_separate_snapshots(snapshot, monkeypatch):
    monkeypatch.setattr(ui_services, "open_index", Mock(side_effect=[Mock(), Mock()]))
    a, b = ui_services.LocalSearch(), ui_services.LocalSearch()
    for service in (a, b):
        service.search([], "rice", {})
    left, right = Path(a.sandbox.name), Path(b.sandbox.name)
    assert left != right and a.index is not b.index
    a.close()
    a.close()
    assert not left.exists() and right.exists()
    b.close()
    assert not right.exists()


@pytest.mark.parametrize("stage", ["open", "encode"])
def test_failed_snapshot_released_and_retryable(snapshot, monkeypatch, stage):
    failure = IndexUnavailable("synthetic failure")
    broken, healthy = Mock(), Mock()
    broken.search.side_effect = failure
    healthy.search.return_value = {1: 0.9}
    loader = Mock(side_effect=[failure if stage == "open" else broken, healthy])
    monkeypatch.setattr(ui_services, "open_index", loader)
    k = kitchen()
    k.discover("rice", "hybrid", False)
    assert k.page.effective_mode == "structured" and k.page.fallback_reason == "semantic_unavailable"
    assert k.search_service.index is k.search_service.sandbox is None
    assert not loader.call_args.kwargs["path"].exists()
    if stage == "encode":
        broken.close.assert_called_once()
    k.discover("rice", "hybrid", False)
    assert k.page.effective_mode == "hybrid"
    k.search_service.close()


def test_missing_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_services, "ROOT", tmp_path)
    k = kitchen()
    k.discover("rice", "semantic", False)
    assert k.page.effective_mode == "structured" and k.page.fallback_reason == "semantic_unavailable"
    assert k.search_service.sandbox is None and not list(tmp_path.iterdir())


def test_safe_cleanup_warning(caplog):
    sandbox, index = Mock(), Mock()
    sandbox.cleanup.side_effect = PermissionError("private-path")
    index.close.side_effect = RuntimeError("private-path")
    ui_services.LocalSearch._release(index, sandbox)
    assert "private-path" not in caplog.text
    assert "Chroma client" in caplog.text and "Temporary search files" in caplog.text
