from app.edit.models import EditOp, EditOpType
from app.store.commands import CommandRecord, CommandStatus, CommandStore
from app.store.db import connect


def make_store(tmp_path):
    return CommandStore(connect(str(tmp_path / "t.db")))


def test_create_and_latest(tmp_path):
    store = make_store(tmp_path)
    store.create("c1", "p1", "shorten it")
    rec = store.latest("p1")
    assert rec.id == "c1" and rec.status == CommandStatus.RUNNING
    assert store.latest("nope") is None


def test_save_proposal_roundtrip(tmp_path):
    store = make_store(tmp_path)
    store.create("c1", "p1", "shorten it")
    ops = [EditOp(type=EditOpType.REMOVE_BLOCK, block_id="sec-1/p-1")]
    store.save_proposal("c1", intent="shorten", ops=ops,
                        diff=[{"block_id": "sec-1/p-1"}], warnings=["w"])
    rec = store.latest("p1")
    assert rec.status == CommandStatus.PROPOSED
    assert rec.ops[0].type == EditOpType.REMOVE_BLOCK
    assert rec.diff == [{"block_id": "sec-1/p-1"}] and rec.warnings == ["w"]


def test_status_transitions_and_get(tmp_path):
    store = make_store(tmp_path)
    store.create("c1", "p1", "x")
    store.set_status("c1", CommandStatus.FAILED, error="boom")
    rec = store.get("c1")
    assert rec.status == CommandStatus.FAILED and rec.error == "boom"
    import pytest
    with pytest.raises(KeyError):
        store.set_status("nope", CommandStatus.APPLIED)
