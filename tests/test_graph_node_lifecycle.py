from pathlib import Path
from tempfile import TemporaryDirectory

from eve.core.load import load_source
from eve.operations.transaction import apply_candidate_node, apply_isolated
from eve.runtime.engine import execute, prepare
from eve.session import SessionStore
from eve.store.codec import dumps_graph, loads_graph
from eve.store.sqlite import connect


def _constant_program(function_count: int = 30) -> str:
    lines = ["fn main()", "    return 0", ""]
    for index in range(function_count):
        lines += [f"fn f{index}()", f"    return {index}", ""]
    return "\n".join(lines)


def _record_program() -> str:
    return """\
User(id:Int, name:Str)

fn main()
    return 0
"""


def _value(program):
    prepared = prepare(program, entry="main")
    assert prepared.ok, prepared.diagnostics
    executed = execute(prepared.executable)
    assert executed.ok, executed.diagnostics
    return executed.value


def _symbol_ids(program):
    return {name: entity.symbol_id for name, entity in program.graph.functions.items()}


def test_constant_program_keeps_bounded_live_nodes_after_repeated_replacements():
    program = load_source(_constant_program(6), filename="nodes.eve")
    program = apply_isolated(program, "replace main.return = 1\n")
    baseline = len(program.graph.nodes)
    identities = _symbol_ids(program)
    first_selector = program.graph.functions["main"].decl.node_id
    for step in range(2, 12):
        program = apply_isolated(program, f"replace main.return = {step}\n")
        assert len(program.graph.nodes) == baseline
        assert _symbol_ids(program) == identities
        assert program.graph.functions["main"].decl.node_id != first_selector
        assert first_selector not in program.graph.nodes
    for extra in (50, 100):
        while program.revision < extra + 1:
            program = apply_isolated(program, f"replace main.return = {program.revision}\n")
        assert len(program.graph.nodes) == baseline
        assert _symbol_ids(program) == identities


def test_session_replacements_do_not_accumulate_obsolete_nodes():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(_constant_program())
        published = store.publish_patch(info.session_id, 1, "p1", "replace main.return = 1\n")
        assert published.ok
        baseline_program = store.program(info.session_id)
        baseline = len(baseline_program.graph.nodes)
        identities = _symbol_ids(baseline_program)
        old_selector = baseline_program.graph.functions["main"].decl.node_id
        for revision in range(2, 101):
            result = store.publish_patch(
                info.session_id,
                revision,
                f"p{revision}",
                f"replace main.return = {revision}\n",
            )
            assert result.ok, result.diagnostics
            if revision in {10, 50, 100}:
                current = store.program(info.session_id)
                historical = store.program(info.session_id, revision=1)
                assert len(current.graph.nodes) == baseline
                assert _symbol_ids(current) == identities
                assert _value(historical) == 0
                assert _value(current) == revision
                assert old_selector not in current.graph.nodes
                snapshot, candidate = store.prepare_candidate(info.session_id, current.revision)
                from eve.ast.nodes import IntLit

                diagnostics = apply_candidate_node(
                    candidate,
                    old_selector,
                    2,
                    IntLit(span=snapshot.module.functions[0].span, value=7),
                )
                assert diagnostics


def test_rename_undo_reopen_and_mixed_edits_keep_bounded_nodes_and_identities():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(_record_program())
        first = store.program(info.session_id)
        field_id = first.graph.field_ids["User"]["name"]
        function_id = first.graph.functions["main"].symbol_id
        renamed = store.publish_patch(info.session_id, 1, "r1", "rename User.name -> fullName\n")
        assert renamed.ok
        after_rename = store.program(info.session_id)
        rename_nodes = len(after_rename.graph.nodes)
        assert after_rename.graph.field_ids["User"]["fullName"] == field_id
        mixed = store.publish_patch(info.session_id, 2, "m1", "replace main.return = 4\n")
        assert mixed.ok
        after_mixed = store.program(info.session_id)
        assert after_mixed.graph.functions["main"].symbol_id == function_id
        undone = store.undo(info.session_id, 3, "u1")
        assert undone.ok
        restored = store.program(info.session_id)
        assert restored.graph.functions["main"].symbol_id == function_id
        assert restored.graph.field_ids["User"]["fullName"] == field_id
        reopened = SessionStore(path).program(info.session_id)
        assert len(reopened.graph.nodes) == len(restored.graph.nodes)
        later = SessionStore(path)
        for revision in range(4, 14):
            result = later.publish_patch(
                info.session_id,
                revision,
                f"p{revision}",
                f"replace main.return = {revision}\n",
            )
            assert result.ok
        current = later.program(info.session_id)
        assert current.graph.functions["main"].symbol_id == function_id
        assert current.graph.field_ids["User"]["fullName"] == field_id
        assert len(current.graph.nodes) <= rename_nodes + 2
        historical = later.program(info.session_id, revision=2)
        assert historical.graph.field_ids["User"]["fullName"] == field_id
        assert _value(later.program(info.session_id, revision=1)) == 0


def test_restore_drops_obsolete_persisted_function_nodes_without_rewriting_history():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "session.sqlite"
        store = SessionStore(path)
        info = store.create_from_source(_constant_program(6))
        program = store.program(info.session_id)
        live_count = len(program.graph.nodes)
        bloated = program.graph.copy()
        from eve.core.graph import GraphNode

        for index in range(20):
            node_id = f"obsolete:r0:n{index}"
            bloated.nodes[node_id] = GraphNode(node_id=node_id, kind="function", owner="main", span=None)
        conn = connect(path)
        try:
            conn.execute(
                "UPDATE revisions SET graph_json = ? WHERE session_id = ? AND revision = 1",
                (dumps_graph(bloated), info.session_id),
            )
        finally:
            conn.close()
        restored = SessionStore(path).program(info.session_id)
        assert "obsolete:r0:n0" not in restored.graph.nodes
        assert len(restored.graph.nodes) == live_count
        assert restored.graph.functions["main"].symbol_id == program.graph.functions["main"].symbol_id
        conn = connect(path)
        try:
            raw = loads_graph(
                conn.execute(
                    "SELECT graph_json FROM revisions WHERE session_id = ? AND revision = 1",
                    (info.session_id,),
                ).fetchone()["graph_json"]
            )
        finally:
            conn.close()
        assert "obsolete:r0:n0" in raw.nodes
