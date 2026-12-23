from pathlib import Path
from tempfile import TemporaryDirectory

from eve.api import load_file, run_file
from eve.core.consolidate import export_program
from eve.runtime.engine import execute, prepare
from eve.session import SessionStore
from eve.store.codec import dumps_graph, loads_graph
from eve.store.sqlite import STORAGE_VERSION, StoreError, connect, initialize_store


BASE = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    return a + b
"""

HOLED = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    ?formula
"""


def _value(program):
    prepared = prepare(program, entry="main")
    assert prepared.ok, prepared.diagnostics
    executed = execute(prepared.executable)
    assert executed.ok, executed.diagnostics
    return executed.value


def test_graph_codec_roundtrip_preserves_identities_and_holes():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "codec.sqlite")
        info = store.create_from_source(HOLED)
        program = store.program(info.session_id)
        encoded = dumps_graph(program.graph)
        restored = loads_graph(encoded)
        assert restored.lineage_id == program.graph.lineage_id
        assert restored.state_id == program.graph.state_id
        assert restored.functions["calculate"].symbol_id == program.graph.functions["calculate"].symbol_id
        hole_id = program.graph.functions["calculate"].hole_ids["formula"]
        assert restored.holes[hole_id].name == "formula"
        assert restored.next_id == program.graph.next_id


def test_create_reopen_and_historical_revision_survive_restart():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE, filename="memory.eve")
        calc_id = store.program(info.session_id).graph.functions["calculate"].symbol_id
        published = store.publish_patch(
            info.session_id,
            1,
            "p1",
            "replace calculate.return = a * b\n",
        )
        assert published.ok
        assert published.revision == 2
        reopened = SessionStore(path)
        live = reopened.open_session(info.session_id)
        assert live.revision == 2
        current = reopened.program(info.session_id)
        historical = reopened.program(info.session_id, revision=1)
        assert current.graph.functions["calculate"].symbol_id == calc_id
        assert historical.graph.functions["calculate"].symbol_id == calc_id
        assert _value(current) == 24
        assert _value(historical) == 10
        assert current.graph.state_id != historical.graph.state_id
        meta = reopened.revision_info(info.session_id, 2)
        assert meta.parent_revision == 1
        assert meta.change["method"] == "patch"
        assert reopened.history(info.session_id)[0].revision == 1


def test_export_is_portable_and_does_not_need_the_session_database():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = SessionStore(root / "session.sqlite")
        info = store.create_from_source(BASE)
        published = store.publish_patch(info.session_id, 1, "p1", "replace calculate.return = a * b\n")
        assert published.ok
        exported = store.export_to(info.session_id, root / "out" / "program.eve")
        store_path = root / "session.sqlite"
        store_path.unlink()
        wal = Path(str(store_path) + "-wal")
        shm = Path(str(store_path) + "-shm")
        if wal.exists():
            wal.unlink()
        if shm.exists():
            shm.unlink()
        result = run_file(exported)
        assert result.ok
        assert result.value == 24
        second = export_program(load_file(exported))
        assert second == exported.read_text(encoding="utf-8")


def test_missing_mutation_metadata_does_not_create_receipts():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(BASE)
        missing = store.publish_patch(info.session_id, 1, None, "replace calculate.return = a * b\n")
        assert missing.diagnostic_codes() == ["INVALID_REQUEST"]
        conn = connect(store.path)
        try:
            count = conn.execute("SELECT COUNT(*) AS n FROM receipts").fetchone()["n"]
        finally:
            conn.close()
        assert count == 0
        assert store.open_session(info.session_id).revision == 1


def test_incompatible_storage_version_is_rejected():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        initialize_store(path)
        conn = connect(path)
        try:
            conn.execute("UPDATE meta SET value = '99' WHERE key = 'storage_version'")
        finally:
            conn.close()
        try:
            SessionStore(path)
            raise AssertionError("incompatible storage version was accepted")
        except StoreError as exc:
            assert exc.code == "STORAGE_VERSION"
        assert STORAGE_VERSION == 1


def test_discarded_session_returns_session_gone_and_cannot_reuse_identity():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(BASE, session_id="keep-me")
        discarded = store.discard_session(info.session_id, base=1, op="d1")
        assert discarded.ok
        gone = store.publish_patch(info.session_id, 1, "p1", "replace calculate.return = a * b\n")
        assert gone.diagnostic_codes() == ["SESSION_GONE"]
        try:
            store.open_session(info.session_id)
            raise AssertionError("discarded session reopened")
        except StoreError as exc:
            assert exc.code == "SESSION_GONE"
        try:
            store.create_from_source(BASE, session_id="keep-me")
            raise AssertionError("discarded identity was reused")
        except StoreError as exc:
            assert exc.code == "E16"
