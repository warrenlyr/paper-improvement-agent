from app.store.db import connect
from app.store.papers import PaperStatus, PaperStore
from tests.helpers import make_document


def _store(tmp_path) -> PaperStore:
    return PaperStore(connect(str(tmp_path / "t.db")))


def test_get_unknown_returns_none(tmp_path):
    assert _store(tmp_path).get("nope") is None


def test_create_then_get(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "tiny.pdf")
    record = store.get("p1")
    assert record.id == "p1"
    assert record.filename == "tiny.pdf"
    assert record.status == PaperStatus.PARSING
    assert record.error is None


def test_save_and_load_ir_round_trips(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "tiny.pdf")
    doc = make_document()
    store.save_ir("p1", doc)
    assert store.load_ir("p1") == doc


def test_status_transitions_and_failure(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "tiny.pdf")
    store.set_status("p1", PaperStatus.RESOLVING)
    assert store.get("p1").status == PaperStatus.RESOLVING
    store.set_status("p1", PaperStatus.FAILED, error="GROBID unreachable")
    record = store.get("p1")
    assert record.status == PaperStatus.FAILED
    assert "GROBID" in record.error


def test_load_ir_none_before_save(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "tiny.pdf")
    assert store.load_ir("p1") is None


def test_writes_to_unknown_paper_raise(tmp_path):
    import pytest

    store = _store(tmp_path)
    with pytest.raises(KeyError):
        store.save_ir("ghost", make_document())
    with pytest.raises(KeyError):
        store.set_status("ghost", PaperStatus.READY)


def test_set_progress_roundtrip(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "f.pdf")
    store.set_progress("p1", 3, 10)
    rec = store.get("p1")
    assert (rec.progress_done, rec.progress_total) == (3, 10)


def test_set_progress_unknown_paper_raises(tmp_path):
    import pytest

    store = _store(tmp_path)
    with pytest.raises(KeyError):
        store.set_progress("ghost", 1, 2)
