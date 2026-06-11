from app.store.db import connect
from app.store.resolution_cache import ResolutionCache


def test_get_missing_returns_none(tmp_path):
    cache = ResolutionCache(connect(str(tmp_path / "t.db")))
    assert cache.get("nope") is None


def test_positive_and_negative_round_trip(tmp_path):
    cache = ResolutionCache(connect(str(tmp_path / "t.db")))
    cache.put("fp1", "https://openalex.org/W1", 0.9)
    hit = cache.get("fp1")
    assert hit.external_id == "https://openalex.org/W1"
    assert hit.match_confidence == 0.9
    cache.put("fp2", None, 0.3)
    miss = cache.get("fp2")
    assert miss.external_id is None
    assert miss.match_confidence == 0.3


def test_put_overwrites(tmp_path):
    cache = ResolutionCache(connect(str(tmp_path / "t.db")))
    cache.put("fp", None, None)
    cache.put("fp", "id2", 0.8)
    assert cache.get("fp").external_id == "id2"
