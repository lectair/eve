import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from eve.session import SessionStore
from eve.store.sqlite import StoreError, connect


BASE = """\
fn main()
    return 1
"""


def _session(root: Path, source_name: str = "main.eve"):
    source = root / source_name
    source.write_text(BASE, encoding="utf-8")
    store = SessionStore(root / "session.sqlite")
    info = store.create_from_file(source, root=root)
    published = store.publish_patch(info.session_id, 1, "p1", "replace main.return = 99\n")
    assert published.ok
    return store, info, source


def _assert_store_intact(path: Path, session_id: str) -> None:
    conn = connect(path)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        assert row[0] == "ok"
    finally:
        conn.close()
    store = SessionStore(path)
    info = store.open_session(session_id)
    assert info.revision == 2
    assert store.history(session_id)[0].revision == 1


def _export_rejected(store: SessionStore, session_id: str, destination: Path) -> None:
    with pytest.raises(StoreError) as caught:
        store.export_to(session_id, destination)
    assert caught.value.code in {"E16", "EXPORT_PROTECTED"}
    leftovers = list(Path(destination).parent.glob("*.eve-export-*"))
    leftovers += list(Path(destination).parent.glob(".eve-export-*"))
    assert leftovers == []


def test_export_refuses_database_and_sidecar_paths():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store, info, source = _session(root)
        original = source.read_text(encoding="utf-8")
        db = store.path
        for destination in (
            db,
            Path(str(db) + "-wal"),
            Path(str(db) + "-shm"),
            Path(str(db) + "-journal"),
            Path("session.sqlite"),
        ):
            previous = destination.read_bytes() if destination.exists() else None
            cwd = Path.cwd()
            try:
                if destination == Path("session.sqlite"):
                    os.chdir(root)
                _export_rejected(store, info.session_id, destination)
            finally:
                os.chdir(cwd)
            if previous is None:
                assert not destination.exists() or destination.suffix in {".sqlite-wal", ".sqlite-shm", ".sqlite-journal"} or str(destination).endswith(("-wal", "-shm", "-journal"))
            else:
                assert destination.read_bytes() == previous
        assert source.read_text(encoding="utf-8") == original
        _assert_store_intact(db, info.session_id)


def test_export_refuses_hard_link_alias_of_original_source():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store, info, source = _session(root)
        alias = root / "alias.eve"
        try:
            alias.hardlink_to(source)
        except OSError:
            pytest.skip("hard links are unavailable")
        original = source.read_text(encoding="utf-8")
        _export_rejected(store, info.session_id, alias)
        assert source.read_text(encoding="utf-8") == original
        assert alias.read_text(encoding="utf-8") == original
        _assert_store_intact(store.path, info.session_id)


def test_export_refuses_symlink_alias_of_original_source():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store, info, source = _session(root)
        alias = root / "alias.eve"
        try:
            alias.symlink_to(source)
        except OSError:
            pytest.skip("symbolic links are unavailable")
        original = source.read_text(encoding="utf-8")
        _export_rejected(store, info.session_id, alias)
        assert source.read_text(encoding="utf-8") == original
        _assert_store_intact(store.path, info.session_id)


def test_export_refuses_hard_link_alias_of_database():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store, info, source = _session(root)
        alias = root / "db-alias.sqlite"
        try:
            alias.hardlink_to(store.path)
        except OSError:
            pytest.skip("hard links are unavailable")
        original_db = store.path.read_bytes()
        _export_rejected(store, info.session_id, alias)
        assert store.path.read_bytes() == original_db
        _assert_store_intact(store.path, info.session_id)
        assert source.read_text(encoding="utf-8") == BASE


def test_valid_export_uses_safe_replacement_and_leaves_no_temporary_files():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store, info, source = _session(root)
        destination = root / "out" / "exported.eve"
        destination.parent.mkdir()
        destination.write_text("old\n", encoding="utf-8")
        exported = store.export_to(info.session_id, destination)
        assert exported == destination
        text = destination.read_text(encoding="utf-8")
        assert "return 99" in text
        assert source.read_text(encoding="utf-8") == BASE
        leftovers = list(destination.parent.glob("*eve-export*"))
        assert leftovers == []
        _assert_store_intact(store.path, info.session_id)
