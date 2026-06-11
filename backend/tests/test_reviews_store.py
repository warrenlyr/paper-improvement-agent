from app.agent.models import Finding, FindingType, ReviewResult, ReviewStats
from app.store.db import connect
from app.store.reviews import ReviewStatus, ReviewStore


def make_store(tmp_path):
    return ReviewStore(connect(str(tmp_path / "t.db")))


def test_create_and_latest(tmp_path):
    store = make_store(tmp_path)
    store.create("r1", "p1")
    rec = store.latest("p1")
    assert rec.id == "r1" and rec.status == ReviewStatus.RUNNING
    assert store.latest("nope") is None


def test_save_result_and_done(tmp_path):
    store = make_store(tmp_path)
    store.create("r1", "p1")
    result = ReviewResult(
        findings=[Finding(type=FindingType.MISSING_WORK, claim_text="c", message="m")],
        stats=ReviewStats(claims_total=1),
    )
    store.save_result("r1", result)
    store.set_status("r1", ReviewStatus.DONE)
    rec = store.latest("p1")
    assert rec.status == ReviewStatus.DONE
    assert rec.result.findings[0].claim_text == "c"


def test_latest_returns_newest(tmp_path):
    store = make_store(tmp_path)
    store.create("r1", "p1")
    store.create("r2", "p1")
    assert store.latest("p1").id == "r2"


def test_progress_and_failure(tmp_path):
    store = make_store(tmp_path)
    store.create("r1", "p1")
    store.set_progress("r1", 2, 5)
    store.set_status("r1", ReviewStatus.FAILED, error="boom")
    rec = store.latest("p1")
    assert (rec.progress_done, rec.progress_total) == (2, 5)
    assert rec.status == ReviewStatus.FAILED and rec.error == "boom"
