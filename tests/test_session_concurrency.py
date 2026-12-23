from __future__ import annotations

import multiprocessing
from pathlib import Path
from tempfile import TemporaryDirectory

from eve.runtime.engine import execute, prepare
from eve.session import SessionStore
from eve.store.sqlite import connect
from session_mp import (
    crash_before_commit_worker,
    delayed_duplicate_worker,
    lost_response_worker,
    publish_patch_worker,
)


BASE = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    return a + b
"""

CTX = multiprocessing.get_context("spawn")
ROUNDS = 3


def _value(program):
    prepared = prepare(program, entry="main")
    assert prepared.ok, prepared.diagnostics
    executed = execute(prepared.executable)
    assert executed.ok, executed.diagnostics
    return executed.value


def _collect(queue, count, timeout=30):
    items = []
    for _ in range(count):
        items.append(queue.get(timeout=timeout))
    return items


def test_b01_eight_writers_one_commit_seven_stale_conflicts():
    for round_index in range(ROUNDS):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / f"b01-{round_index}.sqlite"
            store = SessionStore(path)
            info = store.create_from_source(BASE)
            barrier = CTX.Barrier(8)
            queue = CTX.Queue()
            workers = []
            for index in range(8):
                process = CTX.Process(
                    target=publish_patch_worker,
                    args=(
                        {
                            "store": str(path),
                            "session_id": info.session_id,
                            "base": 1,
                            "op": f"w{index}",
                            "text": f"replace calculate.return = {index}\n",
                            "barrier": barrier,
                            "queue": queue,
                        },
                    ),
                )
                workers.append(process)
                process.start()
            results = _collect(queue, 8)
            for process in workers:
                process.join(timeout=30)
                assert process.exitcode == 0
            assert all("error" not in item for item in results), results
            successes = [item for item in results if item["ok"] and not item["replay"]]
            conflicts = [item for item in results if item["codes"] == ["STALE_BASE"]]
            assert len(successes) == 1, results
            assert len(conflicts) == 7, results
            live = SessionStore(path)
            head = live.open_session(info.session_id)
            assert head.revision == 2
            history = live.history(info.session_id)
            assert [item.revision for item in history] == [1, 2]
            conn = connect(path)
            try:
                receipts = conn.execute(
                    "SELECT COUNT(*) AS n FROM receipts WHERE session_id = ?",
                    (info.session_id,),
                ).fetchone()["n"]
            finally:
                conn.close()
            assert receipts == 1
            winner = int(successes[0]["op"][1:])
            assert _value(live.program(info.session_id)) == winner


def test_b02_eight_deliveries_of_the_same_mutation_replay():
    for round_index in range(ROUNDS):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / f"b02-{round_index}.sqlite"
            store = SessionStore(path)
            info = store.create_from_source(BASE)
            barrier = CTX.Barrier(8)
            queue = CTX.Queue()
            workers = []
            text = "replace calculate.return = a * b\n"
            for _index in range(8):
                process = CTX.Process(
                    target=publish_patch_worker,
                    args=(
                        {
                            "store": str(path),
                            "session_id": info.session_id,
                            "base": 1,
                            "op": "same",
                            "text": text,
                            "barrier": barrier,
                            "queue": queue,
                        },
                    ),
                )
                workers.append(process)
                process.start()
            results = _collect(queue, 8)
            for process in workers:
                process.join(timeout=30)
                assert process.exitcode == 0
            assert all("error" not in item for item in results), results
            originals = [item for item in results if item["ok"] and not item["replay"]]
            replays = [item for item in results if item["ok"] and item["replay"]]
            assert len(originals) == 1, results
            assert len(replays) == 7, results
            assert all(item["revision"] == 2 for item in results)
            live = SessionStore(path)
            assert live.open_session(info.session_id).revision == 2
            mismatch = live.publish_patch(info.session_id, 1, "same", "replace calculate.return = a - b\n")
            assert mismatch.diagnostic_codes() == ["OP_MISMATCH"]
            later = live.publish_patch(info.session_id, 2, "later", "replace main.return = calculate(6, 4) + 1\n")
            assert later.ok
            replay = live.publish_patch(info.session_id, 1, "same", text)
            assert replay.ok and replay.replay
            assert replay.revision == 2
            assert replay.head == 3
            conn = connect(path)
            try:
                revisions = conn.execute(
                    "SELECT COUNT(*) AS n FROM revisions WHERE session_id = ?",
                    (info.session_id,),
                ).fetchone()["n"]
                receipts = conn.execute(
                    "SELECT COUNT(*) AS n FROM receipts WHERE session_id = ?",
                    (info.session_id,),
                ).fetchone()["n"]
            finally:
                conn.close()
            assert revisions == 3
            assert receipts == 2


def test_b02_duplicate_during_preparation_replays_instead_of_stale_base():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)
        started = CTX.Event()
        release = CTX.Event()
        queue = CTX.Queue()
        text = "replace calculate.return = a * b\n"
        duplicate = CTX.Process(
            target=delayed_duplicate_worker,
            args=(
                {
                    "store": str(path),
                    "session_id": info.session_id,
                    "base": 1,
                    "op": "dup",
                    "text": text,
                    "started": started,
                    "release": release,
                    "queue": queue,
                },
            ),
        )
        duplicate.start()
        assert started.wait(timeout=30)
        winner = store.publish_patch(info.session_id, 1, "dup", text)
        assert winner.ok and not winner.replay
        release.set()
        result = queue.get(timeout=30)
        duplicate.join(timeout=30)
        assert duplicate.exitcode == 0
        assert "error" not in result, result
        assert result["ok"] and result["replay"]
        assert result["revision"] == 2
        assert result["codes"] == []
        assert SessionStore(path).open_session(info.session_id).revision == 2


def test_b03_multiprocess_rollback_and_lost_response():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)
        queue = CTX.Queue()
        crash = CTX.Process(
            target=crash_before_commit_worker,
            args=(
                {
                    "store": str(path),
                    "session_id": info.session_id,
                    "base": 1,
                    "op": "crash",
                    "text": "replace calculate.return = a * b\n",
                    "queue": queue,
                },
            ),
        )
        crash.start()
        crashed = queue.get(timeout=30)
        crash.join(timeout=30)
        assert crashed.get("crashed"), crashed
        live = SessionStore(path)
        assert live.open_session(info.session_id).revision == 1
        assert [item.revision for item in live.history(info.session_id)] == [1]
        lost = CTX.Process(
            target=lost_response_worker,
            args=(
                {
                    "store": str(path),
                    "session_id": info.session_id,
                    "base": 1,
                    "op": "lost",
                    "text": "replace calculate.return = a * b\n",
                    "queue": queue,
                },
            ),
        )
        lost.start()
        lost_result = queue.get(timeout=30)
        lost.join(timeout=30)
        assert lost_result.get("lost"), lost_result
        recovered = SessionStore(path)
        replay = recovered.publish_patch(info.session_id, 1, "lost", "replace calculate.return = a * b\n")
        assert replay.ok and replay.replay
        assert replay.revision == 2
        assert recovered.open_session(info.session_id).revision == 2
        assert _value(recovered.program(info.session_id)) == 24


def test_b04_undo_after_restart_rejects_old_base():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)
        assert store.publish_patch(info.session_id, 1, "p1", "replace calculate.return = a * b\n").ok
        reopened = SessionStore(path)
        undone = reopened.undo(info.session_id, 2, "u1")
        assert undone.ok
        assert undone.revision == 3
        stale = reopened.publish_patch(info.session_id, 2, "old", "replace main.return = 0\n")
        assert stale.diagnostic_codes() == ["STALE_BASE"]
        assert _value(reopened.program(info.session_id)) == 10
        assert [item.revision for item in reopened.history(info.session_id)] == [1, 2, 3]


def test_b05_worktree_isolation_and_portable_export():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        left = root / "wt-a"
        right = root / "wt-b"
        for tree in (left, right):
            (tree / "pkg").mkdir(parents=True)
            (tree / "pkg" / "main.eve").write_text(BASE, encoding="utf-8")
        left_store = SessionStore(left / "sessions.sqlite")
        right_store = SessionStore(right / "sessions.sqlite")
        left_a = left_store.create_from_file(left / "pkg" / "main.eve", root=left)
        left_b = left_store.create_from_file(left / "pkg" / "main.eve", root=left)
        right_session = right_store.create_from_file(right / "pkg" / "main.eve", root=right)
        assert left_a.source_relpath == right_session.source_relpath == "pkg/main.eve"
        assert left_store.publish_patch(left_a.session_id, 1, "a", "replace calculate.return = a * b\n").ok
        reopened = SessionStore(left / "sessions.sqlite")
        assert reopened.open_session(left_a.session_id).revision == 2
        assert _value(reopened.program(left_b.session_id)) == 10
        assert _value(right_store.program(right_session.session_id)) == 10
        exported = reopened.export_to(left_a.session_id, left / "exported.eve")
        assert (left / "pkg" / "main.eve").read_text(encoding="utf-8") == BASE
        from eve.api import run_file

        result = run_file(exported)
        assert result.ok and result.value == 24
