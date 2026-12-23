from pathlib import Path
from tempfile import TemporaryDirectory

from eve.core.consolidate import ConsolidateError, export_program
from eve.core.load import load_source
from eve.runtime.engine import prepare
from eve.session import SessionStore
from eve.store.sqlite import StoreError


FAILED_TYPE = """\
fn main()
    return 42

fn fee()
    return 1

replace fee.return = true + 1
"""

FAILED_TARGET = """\
fn main()
    return 42

fn fee()
    return 1

replace missing.return = 1
"""

FAILED_BATCH = """\
fn main()
    return 42

fn fee()
    return 1

begin
    replace fee.return = true + 1
commit
"""

UNRELATED = """\
fn main()
    return 6

fn broken()
    return true + 1
"""


def test_failed_type_edit_survives_session_restore_and_export_is_rejected():
    loaded = load_source(FAILED_TYPE, filename="failed.eve")
    assert loaded.failed_publication
    assert any(item.code == "E12" and item.owner == "fee" for item in loaded.diagnostics)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(FAILED_TYPE, filename="failed.eve")
        restored = store.program(info.session_id)
        assert restored.failed_publication
        failure = [item for item in restored.diagnostics if item.code == "E12"]
        assert failure
        assert failure[0].owner == "fee"
        assert failure[0].span is not None
        try:
            store.export_source(info.session_id)
            raise AssertionError("failed publication was exported")
        except StoreError:
            pass
        reopened = SessionStore(path).program(info.session_id)
        assert reopened.failed_publication
        assert any(item.code == "E12" and item.owner == "fee" for item in reopened.diagnostics)
        codes = [item.code for item in reopened.diagnostics]
        assert codes.count("E12") == 1
        try:
            export_program(reopened)
            raise AssertionError("core export accepted a failed publication")
        except ConsolidateError:
            pass
        prepared = prepare(reopened, entry="main")
        assert not prepared.ok


def test_missing_target_and_failed_batch_keep_actionable_diagnostics_after_restart():
    for source, code in ((FAILED_TARGET, "E18"), (FAILED_BATCH, "E12")):
        loaded = load_source(source)
        assert loaded.failed_publication
        assert any(item.code == code for item in loaded.diagnostics)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.sqlite"
            info = SessionStore(path).create_from_source(source)
            restored = SessionStore(path).program(info.session_id)
            assert restored.failed_publication
            match = next(item for item in restored.diagnostics if item.code == code)
            assert match.target or match.owner
            try:
                SessionStore(path).export_source(info.session_id)
                raise AssertionError("rejected source exported after restart")
            except StoreError:
                pass


def test_historical_valid_revision_remains_explicitly_readable():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source("fn main()\n    return 1\n")
        assert store.publish_patch(info.session_id, 1, "p1", "replace main.return = 2\n").ok
        historical = store.program(info.session_id, revision=1)
        assert not historical.failed_publication
        assert store.export_source(info.session_id, revision=1).strip().endswith("return 1")
        assert store.export_source(info.session_id).strip().endswith("return 2")


def test_unrelated_preexisting_error_still_allows_reachable_execution():
    loaded = load_source(UNRELATED)
    assert not loaded.failed_publication
    prepared = prepare(loaded, entry="main")
    assert prepared.ok
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(UNRELATED)
        restored = store.program(info.session_id)
        assert not restored.failed_publication
        prepared = prepare(restored, entry="main")
        assert prepared.ok
