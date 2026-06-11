from app.external.models import Work
from app.store.db import connect
from app.store.work_cache import WorkCache


def make_work(external_id: str = "https://openalex.org/W1") -> Work:
    return Work(
        external_id=external_id,
        source="openalex",
        title="Prior Work",
        authors=["Grace Hopper"],
        year=2019,
        url="https://doi.org/10.1234/example",
        csl={"type": "article-journal", "title": "Prior Work"},
        abstract="We study things.",
        method="keyword",
    )


def test_get_returns_none_when_missing(tmp_path):
    cache = WorkCache(connect(str(tmp_path / "t.db")))
    assert cache.get("doi:10.9/x") is None


def test_put_then_get_round_trips(tmp_path):
    cache = WorkCache(connect(str(tmp_path / "t.db")))
    work = make_work()
    cache.put("doi:10.1234/example", work)
    assert cache.get("doi:10.1234/example") == work


def test_put_overwrites_existing(tmp_path):
    cache = WorkCache(connect(str(tmp_path / "t.db")))
    cache.put("k", make_work())
    newer = make_work().model_copy(update={"title": "Newer"})
    cache.put("k", newer)
    assert cache.get("k").title == "Newer"


def test_cache_persists_across_connections(tmp_path):
    db = str(tmp_path / "t.db")
    WorkCache(connect(db)).put("k", make_work())
    assert WorkCache(connect(db)).get("k") is not None
