from app.agent.models import Verdict
from app.store.claim_cache import ClaimVerificationCache, claim_fingerprint
from app.store.db import connect


def make_cache(tmp_path):
    return ClaimVerificationCache(connect(str(tmp_path / "t.db")))


def test_fingerprint_normalizes_case_and_whitespace():
    assert claim_fingerprint("  Foo   BAR\nbaz ") == "foo bar baz"


def test_roundtrip_and_pair_keying(tmp_path):
    cache = make_cache(tmp_path)
    fp = claim_fingerprint("claim A")
    cache.put(fp, "W1", Verdict.SUPPORTED, "quote", "model-x")
    hit = cache.get(fp, "W1")
    assert hit.verdict == Verdict.SUPPORTED and hit.evidence == "quote"
    assert cache.get(fp, "W2") is None          # same claim, different work
    assert cache.get("other", "W1") is None     # different claim, same work


def test_put_overwrites(tmp_path):
    cache = make_cache(tmp_path)
    cache.put("fp", "W1", Verdict.UNVERIFIABLE, "no abstract", "m")
    cache.put("fp", "W1", Verdict.SUPPORTED, "found it", "m")
    assert cache.get("fp", "W1").verdict == Verdict.SUPPORTED
