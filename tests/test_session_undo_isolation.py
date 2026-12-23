from pathlib import Path
from tempfile import TemporaryDirectory

from eve.api import run_file
from eve.operations.transaction import apply_candidate_text
from eve.runtime.engine import execute, prepare
from eve.session import SessionStore
from eve.store.sqlite import StoreError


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


def test_undo_creates_a_new_revision_and_rejects_old_bases_and_selectors():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)
        published = store.publish_patch(info.session_id, 1, "p1", "replace calculate.return = a * b\n")
        assert published.ok
        current = store.program(info.session_id)
        old_state = current.graph.state_id
        old_selector = next(iter(current.graph.nodes))
        undone = store.undo(info.session_id, 2, "u1")
        assert undone.ok
        assert undone.revision == 3
        restored = store.program(info.session_id)
        assert restored.revision == 3
        assert restored.graph.state_id != old_state
        assert _value(restored) == 10
        stale = store.publish_patch(info.session_id, 2, "p2", "replace main.return = 0\n")
        assert stale.diagnostic_codes() == ["STALE_BASE"]
        _program, candidate = store.prepare_candidate(info.session_id, 3)
        from eve.ast import nodes as ast
        from eve.operations.transaction import apply_candidate_node

        diagnostics = apply_candidate_node(candidate, old_selector, 2, ast.IntLit(span=current.module.functions[0].span, value=1))
        assert diagnostics
        replay = SessionStore(path).undo(info.session_id, 2, "u1")
        assert replay.ok and replay.replay
        assert replay.revision == 3
        assert replay.head == 3


def test_undo_after_restart_keeps_monotonic_revisions():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(BASE)
        assert store.publish_patch(info.session_id, 1, "p1", "replace calculate.return = a * b\n").ok
        reopened = SessionStore(path)
        undone = reopened.undo(info.session_id, 2, "u1")
        assert undone.ok
        assert undone.revision == 3
        history = reopened.history(info.session_id)
        assert [item.revision for item in history] == [1, 2, 3]
        assert history[-1].parent_revision == 2
        assert _value(reopened.program(info.session_id, revision=2)) == 24
        assert _value(reopened.program(info.session_id)) == 10


def test_two_sessions_from_the_same_file_keep_independent_candidates():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "main.eve"
        source.write_text(BASE, encoding="utf-8")
        store = SessionStore(root / "session.sqlite")
        first = store.create_from_file(source, root=root)
        second = store.create_from_file(source, root=root)
        assert first.session_id != second.session_id
        program_a, candidate_a = store.prepare_candidate(first.session_id, 1)
        program_b, candidate_b = store.prepare_candidate(second.session_id, 1)
        assert apply_candidate_text(candidate_a, "replace calculate.return = a * b\n") == []
        assert apply_candidate_text(candidate_b, "replace calculate.return = a - b\n") == []
        published = store.publish_patch(first.session_id, 1, "a", "replace calculate.return = a * b\n")
        assert published.ok
        assert _value(store.program(first.session_id)) == 24
        assert _value(store.program(second.session_id)) == 10
        assert source.read_text(encoding="utf-8") == BASE
        failed = store.publish_patch(second.session_id, 1, "b", "replace missing.return = 1\n")
        assert not failed.ok
        assert candidate_b.status == "open"
        assert _value(program_b) == 10
        assert candidate_a.graph is not candidate_b.graph


def test_two_worktrees_with_the_same_relative_path_do_not_share_sessions():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        left = root / "left"
        right = root / "right"
        left.mkdir()
        right.mkdir()
        (left / "src").mkdir()
        (right / "src").mkdir()
        (left / "src" / "main.eve").write_text(BASE, encoding="utf-8")
        (right / "src" / "main.eve").write_text(BASE, encoding="utf-8")
        left_store = SessionStore(left / ".eve" / "sessions.sqlite")
        right_store = SessionStore(right / ".eve" / "sessions.sqlite")
        left_session = left_store.create_from_file(left / "src" / "main.eve", root=left)
        right_session = right_store.create_from_file(right / "src" / "main.eve", root=right)
        assert left_session.source_relpath == right_session.source_relpath == "src/main.eve"
        assert left_session.source_root != right_session.source_root
        assert left_store.publish_patch(left_session.session_id, 1, "l", "replace calculate.return = a * b\n").ok
        assert _value(left_store.program(left_session.session_id)) == 24
        assert _value(right_store.program(right_session.session_id)) == 10
        assert (left / "src" / "main.eve").read_text(encoding="utf-8") == BASE
        assert (right / "src" / "main.eve").read_text(encoding="utf-8") == BASE


def test_external_source_change_blocks_publication_and_preserves_the_draft_session():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "main.eve"
        source.write_text(BASE, encoding="utf-8")
        store = SessionStore(root / "session.sqlite")
        info = store.create_from_file(source, root=root)
        source.write_text(BASE.replace("a + b", "a - b"), encoding="utf-8")
        assert store.source_changed(info.session_id)
        blocked = store.publish_patch(info.session_id, 1, "p1", "replace calculate.return = a * b\n")
        assert blocked.diagnostic_codes() == ["SOURCE_CHANGED"]
        assert store.open_session(info.session_id).revision == 1
        assert _value(store.program(info.session_id)) == 10
        assert "a - b" in source.read_text(encoding="utf-8")


def test_export_refuses_to_overwrite_the_original_file():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "main.eve"
        source.write_text(BASE, encoding="utf-8")
        store = SessionStore(root / "session.sqlite")
        info = store.create_from_file(source, root=root)
        assert store.publish_patch(info.session_id, 1, "p1", "replace calculate.return = a * b\n").ok
        try:
            store.export_to(info.session_id, source)
            raise AssertionError("export overwrote the original file")
        except StoreError as exc:
            assert exc.code == "E16"
        exported = store.export_to(info.session_id, root / "exported.eve")
        assert source.read_text(encoding="utf-8") == BASE
        result = run_file(exported)
        assert result.ok and result.value == 24
