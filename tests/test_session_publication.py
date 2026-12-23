from pathlib import Path
from tempfile import TemporaryDirectory

from eve.runtime.engine import execute, prepare
from eve.session import LostResponse, PublicationHooks, SessionStore
from eve.store.sqlite import connect


BASE = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    return a + b
"""


def _value(program):
    prepared = prepare(program, entry="main")
    assert prepared.ok, prepared.diagnostics
    executed = execute(prepared.executable)
    assert executed.ok, executed.diagnostics
    return executed.value


def test_identical_retry_replays_original_revision_and_reports_current_head():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(BASE)
        first = store.publish_patch(info.session_id, 1, "same", "replace calculate.return = a * b\n")
        later = store.publish_patch(info.session_id, 2, "later", "replace main.return = calculate(6, 4) + 1\n")
        replay = store.publish_patch(info.session_id, 1, "same", "replace calculate.return = a * b\n")
        assert first.ok and later.ok
        assert replay.ok and replay.replay
        assert replay.revision == 2
        assert replay.head == 3
        assert _value(store.program(info.session_id)) == 25
        history = store.history(info.session_id)
        assert [item.revision for item in history] == [1, 2, 3]


def test_reused_operation_identity_with_different_payload_is_op_mismatch():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(BASE)
        first = store.publish_patch(info.session_id, 1, "op", "replace calculate.return = a * b\n")
        mismatch = store.publish_patch(info.session_id, 1, "op", "replace calculate.return = a - b\n")
        assert first.ok
        assert mismatch.diagnostic_codes() == ["OP_MISMATCH"]
        assert store.open_session(info.session_id).revision == 2
        assert _value(store.program(info.session_id)) == 24


def test_stale_base_does_not_apply_against_a_newer_revision():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(BASE)
        first = store.publish_patch(info.session_id, 1, "a", "replace calculate.return = a * b\n")
        stale = store.publish_patch(info.session_id, 1, "b", "replace main.return = 0\n")
        assert first.ok
        assert stale.diagnostic_codes() == ["STALE_BASE"]
        assert stale.head == 2
        assert _value(store.program(info.session_id)) == 24


def test_failed_semantic_patch_does_not_reserve_the_operation_identity():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(BASE)
        failed = store.publish_patch(info.session_id, 1, "op", "replace missing.return = 1\n")
        assert not failed.ok
        retry = store.publish_patch(info.session_id, 1, "op", "replace calculate.return = a * b\n")
        assert retry.ok
        assert retry.revision == 2
        assert _value(store.program(info.session_id)) == 24


def test_receipt_is_rechecked_before_reporting_a_stale_base():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)
        started = {"ready": False}

        def after_prepare() -> None:
            started["ready"] = True
            winner = SessionStore(path)
            published = winner.publish_patch(
                info.session_id,
                1,
                "dup",
                "replace calculate.return = a * b\n",
            )
            assert published.ok

        delayed = SessionStore(path, hooks=PublicationHooks(after_prepare=after_prepare))
        result = delayed.publish_patch(info.session_id, 1, "dup", "replace calculate.return = a * b\n")
        assert started["ready"]
        assert result.ok
        assert result.replay
        assert result.revision == 2
        assert result.head == 2
        assert store.open_session(info.session_id).revision == 2
        conn = connect(path)
        try:
            revisions = conn.execute("SELECT COUNT(*) AS n FROM revisions WHERE session_id = ?", (info.session_id,)).fetchone()["n"]
            receipts = conn.execute("SELECT COUNT(*) AS n FROM receipts WHERE session_id = ?", (info.session_id,)).fetchone()["n"]
        finally:
            conn.close()
        assert revisions == 2
        assert receipts == 1


def test_failure_before_commit_leaves_head_and_history_intact():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)

        def boom() -> None:
            raise RuntimeError("injected failure before commit")

        crashing = SessionStore(path, hooks=PublicationHooks(before_commit=boom))
        try:
            crashing.publish_patch(info.session_id, 1, "op", "replace calculate.return = a * b\n")
            raise AssertionError("injected failure did not abort publication")
        except RuntimeError:
            pass
        assert store.open_session(info.session_id).revision == 1
        assert _value(store.program(info.session_id)) == 10
        retry = store.publish_patch(info.session_id, 1, "op", "replace calculate.return = a * b\n")
        assert retry.ok and not retry.replay
        assert retry.revision == 2
        assert _value(store.program(info.session_id)) == 24


def test_lost_response_after_commit_replays_without_duplicating():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)

        def lost() -> None:
            raise LostResponse()

        losing = SessionStore(path, hooks=PublicationHooks(after_commit=lost))
        try:
            losing.publish_patch(info.session_id, 1, "op", "replace calculate.return = a * b\n")
            raise AssertionError("lost response was not simulated")
        except LostResponse:
            pass
        recovered = SessionStore(path)
        replay = recovered.publish_patch(info.session_id, 1, "op", "replace calculate.return = a * b\n")
        assert replay.ok and replay.replay
        assert replay.revision == 2
        assert recovered.open_session(info.session_id).revision == 2
        assert _value(recovered.program(info.session_id)) == 24


def test_busy_writer_returns_busy_then_identical_retry_succeeds():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)
        holder = connect(path)
        try:
            holder.execute("BEGIN IMMEDIATE")
            busy = store.publish_patch(info.session_id, 1, "op", "replace calculate.return = a * b\n")
            assert busy.diagnostic_codes() == ["BUSY"]
            assert store.open_session(info.session_id).revision == 1
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        retry = store.publish_patch(info.session_id, 1, "op", "replace calculate.return = a * b\n")
        assert retry.ok
        assert retry.revision == 2
        assert _value(store.program(info.session_id)) == 24
