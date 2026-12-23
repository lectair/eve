from eve.api import (
    begin_transaction,
    commit_transaction,
    load_source,
    run_source,
)
from eve.ast import nodes as ast
from eve.core.consolidate import ConsolidateError, export_program
from eve.core.load import load_source as load_source_direct
from eve.operations.transaction import apply_candidate_node, apply_candidate_text
from eve.operations.walk import iter_function_exprs
from eve.runtime.engine import execute, prepare


BASE = """\
fn fee()
    return 2

fn main()
    return 10 + fee()
"""


def _value(program):
    prepared = prepare(program, entry="main")
    assert prepared.ok, prepared.diagnostics
    executed = execute(prepared.executable)
    assert executed.ok, executed.diagnostics
    return executed.value


def _take_node(program):
    return next(
        expr
        for expr in iter_function_exprs(program.graph.functions["main"].decl)
        if isinstance(expr, ast.MethodCall) and expr.name == "take"
    )


def test_same_lineage_divergent_branches_keep_independent_states():
    original = load_source(BASE, filename="same-lineage.eve")
    branch_a = original.apply_source("replace fee.return = 3\n")
    branch_b = original.apply_source("replace fee.return = 4\n")

    assert branch_a.revision == branch_b.revision == 2
    assert branch_a.graph.lineage_id == branch_b.graph.lineage_id == original.graph.lineage_id
    assert branch_a.graph.state_id != branch_b.graph.state_id
    assert _value(branch_a) == 13
    assert _value(branch_b) == 14

    candidate = begin_transaction(branch_a, base=branch_a.revision)
    assert apply_candidate_text(candidate, "replace main.return = 100 + fee()\n") == []
    rejected = commit_transaction(branch_b, candidate)

    assert rejected.diagnostics
    assert any(d.code == "STALE_BASE" for d in rejected.diagnostics)
    assert rejected.revision == branch_b.revision
    assert _value(branch_b) == 14
    assert _value(branch_a) == 13
    assert not prepare(rejected, entry="main").ok


def test_identical_text_branches_are_still_distinct_states():
    original = load_source(BASE, filename="identical-text.eve")
    branch_a = original.apply_source("replace fee.return = 3\n")
    branch_b = original.apply_source("replace fee.return = 3\n")
    assert _value(branch_a) == _value(branch_b) == 13
    assert branch_a.graph.state_id != branch_b.graph.state_id

    candidate = begin_transaction(branch_a, base=branch_a.revision)
    assert apply_candidate_text(candidate, "replace main.return = 100 + fee()\n") == []
    rejected = commit_transaction(branch_b, candidate)
    assert any(d.code == "STALE_BASE" for d in rejected.diagnostics)
    assert _value(branch_b) == 13
    assert _value(branch_a) == 13


def test_copied_confirmed_state_keeps_stable_identity():
    original = load_source(BASE, filename="copy-state.eve")
    published = original.apply_source("replace fee.return = 3\n")
    copied = published.graph.copy()
    assert copied.state_id == published.graph.state_id
    assert copied.lineage_id == published.graph.lineage_id
    candidate = begin_transaction(published, base=published.revision)
    assert apply_candidate_text(candidate, "replace fee.return = 5\n") == []
    committed = commit_transaction(published, candidate)
    assert committed.revision == 3
    assert committed.graph.state_id != published.graph.state_id
    assert _value(committed) == 15
    assert _value(published) == 13


def test_stale_selector_from_sibling_state_is_rejected():
    source = """\
fn main()
    xs = [1, 2, 3]
    return xs.take(2)
"""
    original = load_source(source, filename="sibling-nodes.eve")
    branch_a = original.apply_source("replace main.take.args[0] = 1\n")
    branch_b = original.apply_source("replace main.take.args[0] = 3\n")
    node = _take_node(branch_a)
    candidate = begin_transaction(branch_b, base=branch_b.revision)
    diagnostics = apply_candidate_node(
        candidate,
        node.node_id,
        branch_a.revision,
        ast.Call(
            span=node.span,
            callee="take",
            args=[ast.Arg(span=node.span, value=ast.IntLit(span=node.span, value=1))],
        ),
    )
    assert diagnostics
    rejected = commit_transaction(branch_b, candidate)
    assert rejected.revision == branch_b.revision
    prepared = prepare(branch_b, entry="main")
    assert prepared.ok, prepared.diagnostics
    assert execute(prepared.executable).value == [1, 2, 3]


def test_failed_batch_does_not_silently_execute_previous_revision():
    source = """\
fn main()
    return 42

fn fee()
    return 1

begin
    replace main.return = 99
    replace fee.return = true + 1
commit
"""
    loaded = load_source(source, filename="failed-batch.eve")
    ran = run_source(source, filename="failed-batch.eve")
    assert loaded.revision == 1
    assert loaded.diagnostics
    assert not ran.ok
    assert ran.value != 42
    assert ran.diagnostics
    prepared = prepare(loaded, entry="main")
    assert not prepared.ok

    previous = load_source(
        """\
fn main()
    return 42

fn fee()
    return 1
""",
        filename="failed-batch-previous.eve",
    )
    assert _value(previous) == 42


def test_independent_invalid_function_still_allows_reachable_run():
    source = """\
fn main()
    return 42

fn fee()
    return 1 + true
"""
    ran = run_source(source, filename="independent-invalid.eve")
    loaded = load_source(source, filename="independent-invalid.eve")
    assert ran.ok, ran.diagnostics
    assert ran.value == 42
    assert loaded.diagnostics
    assert not loaded.failed_publication


def test_failed_isolated_edit_on_unreachable_function_blocks_run():
    source = """\
fn main()
    return 42

fn fee()
    return 1

replace fee.return = true + 1
"""
    loaded = load_source(source, filename="unreachable-edit.eve")
    ran = run_source(source, filename="unreachable-edit.eve")
    assert loaded.revision == 1
    assert loaded.failed_publication
    assert not ran.ok
    assert ran.value != 42
    assert not prepare(loaded, entry="main").ok

    api_base = load_source(
        """\
fn main()
    return 42

fn fee()
    return 1
""",
        filename="unreachable-api.eve",
    )
    failed = api_base.apply_source("replace fee.return = true + 1\n")
    assert failed.revision == api_base.revision
    assert failed.diagnostics
    assert not prepare(failed, entry="main").ok
    assert _value(api_base) == 42


def test_failed_edit_in_transitive_dependency_blocks_run():
    source = """\
fn main()
    return fee()

fn fee()
    return 1

replace fee.return = true + 1
"""
    ran = run_source(source, filename="transitive-edit.eve")
    assert not ran.ok
    assert ran.diagnostics


def test_failed_edit_with_pending_reference_blocks_run():
    source = """\
fn main()
    return 1

replace main.return = missing()
"""
    loaded = load_source(source, filename="pending-edit.eve")
    ran = run_source(source, filename="pending-edit.eve")
    assert loaded.revision == 1
    assert not ran.ok
    assert any(d.code == "E03" for d in ran.diagnostics)


def test_source_and_isolated_api_share_transaction_boundaries():
    source = """\
fn main()
    return 0

replace main.return = 1 + true
replace main.return = 7
"""
    loaded = load_source(source, filename="source-api.eve")
    ran = run_source(source, filename="source-api.eve")
    assert loaded.revision == 1
    assert loaded.diagnostics
    assert not ran.ok

    base = load_source("fn main()\n    return 0\n", filename="source-api-base.eve")
    first = base.apply_source("replace main.return = 1 + true\n")
    assert first.revision == base.revision
    assert first.diagnostics
    both = base.apply_source("replace main.return = 1 + true\nreplace main.return = 7\n")
    assert both.revision == base.revision
    assert both.diagnostics
    assert _value(base) == 0


def test_explicit_transaction_can_repair_transient_error():
    source = """\
fn main()
    return 0

begin
    replace main.return = 1 + true
    replace main.return = 7
commit
"""
    loaded = load_source(source, filename="explicit-repair.eve")
    assert not loaded.diagnostics, loaded.diagnostics
    assert loaded.revision == 2
    assert run_source(source, filename="explicit-repair.eve").value == 7

    base = load_source("fn main()\n    return 0\n", filename="explicit-repair-base.eve")
    repaired = base.apply_source(
        """\
begin
    replace main.return = 1 + true
    replace main.return = 7
commit
"""
    )
    assert not repaired.diagnostics, repaired.diagnostics
    assert _value(repaired) == 7


def test_forward_declaration_after_replace_still_loads():
    source = """\
fn main()
    return 0

replace main.return = later()

fn later()
    return 4
"""
    loaded = load_source(source, filename="forward-decl.eve")
    assert not any(d.owner is None for d in loaded.diagnostics), loaded.diagnostics
    assert run_source(source, filename="forward-decl.eve").value == 4
    assert "later" in loaded.functions


def test_later_declaration_survives_failed_edit_recovery():
    source = """\
fn main()
    return 0

replace main.return = true + 1

fn later()
    return 4
"""
    loaded = load_source(source, filename="later-decl.eve")
    assert loaded.revision == 1
    assert "later" in loaded.functions
    assert loaded.failed_publication
    assert not run_source(source, filename="later-decl.eve").ok
    previous = load_source("fn main()\n    return 0\n\nfn later()\n    return 4\n")
    assert _value(previous) == 0


def test_repeated_successful_and_failed_edits_export_after_recovery():
    loaded = load_source(BASE, filename="repeat.eve")
    current = loaded
    for value in (3, 4, 5):
        current = current.apply_source(f"replace fee.return = {value}\n")
        assert not current.failed_publication
    assert _value(current) == 15

    failed = current.apply_source("replace fee.return = true\n")
    assert failed.revision == current.revision
    assert failed.failed_publication
    assert _value(current) == 15
    try:
        export_program(failed)
    except ConsolidateError:
        pass
    else:
        raise AssertionError("failed publication was exported")

    repaired = current.apply_source("replace fee.return = 8\n")
    text = export_program(repaired)
    reloaded = load_source(text, filename="repeat-reload.eve")
    assert _value(reloaded) == 18
    assert export_program(reloaded) == text


def _edit_workload(count: int, mode: str) -> str:
    lines = ["fn main()", "    return 0", "", "fn fee()", "    return 1", ""]
    for index in range(count):
        if mode == "valid":
            lines.append(f"replace main.return = {index + 1}")
        elif mode == "invalid_last":
            if index == count - 1:
                lines.append("replace fee.return = true + 1")
            else:
                lines.append(f"replace main.return = {index + 1}")
        elif mode == "invalid_first":
            if index == 0:
                lines.append("replace fee.return = true + 1")
            else:
                lines.append(f"replace main.return = {index + 1}")
        lines.append("")
    return "\n".join(lines)


def test_load_recovery_work_is_linear_in_edit_count():
    from eve.core.load import LOAD_WORK

    for count in (10, 30, 60, 100):
        valid = load_source_direct(_edit_workload(count, "valid"), filename=f"valid-{count}.eve")
        assert valid.revision == count + 1
        assert not valid.diagnostics
        assert LOAD_WORK["prefix_replays"] == 0
        assert LOAD_WORK["structural_passes"] == 1
        assert LOAD_WORK["transaction_validations"] == count

        last = load_source_direct(_edit_workload(count, "invalid_last"), filename=f"last-{count}.eve")
        assert last.revision == count
        assert last.failed_publication
        assert LOAD_WORK["prefix_replays"] == 0
        assert LOAD_WORK["structural_passes"] == 1
        assert LOAD_WORK["transaction_validations"] <= count

        first = load_source_direct(_edit_workload(count, "invalid_first"), filename=f"first-{count}.eve")
        assert first.revision == 1
        assert first.failed_publication
        assert LOAD_WORK["prefix_replays"] == 0
        assert LOAD_WORK["structural_passes"] == 1
        assert LOAD_WORK["transaction_validations"] <= count
