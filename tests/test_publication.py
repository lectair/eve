from eve.api import (
    begin_transaction,
    commit_transaction,
    load_source,
    run_source,
)
from eve.core.consolidate import ConsolidateError, consolidate, export_program
from eve.operations.transaction import apply_candidate_text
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


def test_stale_candidate_cannot_publish_over_newer_revision():
    program = load_source(BASE, filename="stale.eve")
    first = begin_transaction(program, base=program.revision)
    second = begin_transaction(program, base=program.revision)
    assert apply_candidate_text(first, "replace fee.return = 3\n") == []
    assert apply_candidate_text(second, "replace main.return = 100 + fee()\n") == []

    published = commit_transaction(program, first)
    assert published.revision == 2
    assert published.graph.parent == 1
    assert _value(published) == 13

    rejected = commit_transaction(published, second)
    assert rejected.revision == 2
    assert published.graph.parent == 1
    assert _value(published) == 13
    assert any(d.code == "STALE_BASE" for d in rejected.diagnostics)
    assert "return 3" in consolidate(published)
    fee_id = published.graph.functions["fee"].symbol_id
    assert rejected.graph.functions["fee"].symbol_id == fee_id
    assert not prepare(rejected, entry="main").ok


def test_committed_candidate_cannot_mutate_published_revision():
    program = load_source(BASE, filename="alias.eve")
    candidate = begin_transaction(program, base=program.revision)
    assert apply_candidate_text(candidate, "replace fee.return = 3\n") == []
    published = commit_transaction(program, candidate)
    assert _value(published) == 13
    apply_candidate_text(candidate, "replace fee.return = 7\n")
    assert _value(published) == 13
    assert published.graph is not candidate.graph
    again = commit_transaction(published, candidate)
    assert again.revision == published.revision
    assert _value(published) == 13
    assert again.diagnostics


def test_foreign_candidate_cannot_publish_into_another_program():
    left = load_source(BASE, filename="left.eve")
    right = load_source(
        """\
fn fee()
    return 9

fn main()
    return 1 + fee()
""",
        filename="right.eve",
    )
    candidate = begin_transaction(left, base=left.revision)
    assert apply_candidate_text(candidate, "replace fee.return = 3\n") == []
    rejected = commit_transaction(right, candidate)
    assert rejected.revision == right.revision
    assert _value(right) == 10
    assert _value(left) == 12
    assert rejected.diagnostics


def test_divergent_programs_with_same_revision_are_not_interchangeable():
    left = load_source(BASE, filename="branch-a.eve")
    right = load_source(BASE, filename="branch-b.eve")
    left_edit = begin_transaction(left, base=1)
    apply_candidate_text(left_edit, "replace fee.return = 4\n")
    left2 = commit_transaction(left, left_edit)
    right_edit = begin_transaction(right, base=1)
    apply_candidate_text(right_edit, "replace fee.return = 8\n")
    right2 = commit_transaction(right, right_edit)
    assert left2.revision == right2.revision == 2

    foreign = begin_transaction(left2, base=2)
    apply_candidate_text(foreign, "replace main.return = 1 + fee()\n")
    rejected = commit_transaction(right2, foreign)
    assert rejected.diagnostics
    assert _value(right2) == 18
    assert _value(left2) == 14


def test_repaired_transaction_publishes_and_invalid_final_state_does_not():
    repaired = load_source(
        """\
fn main()
    return 0

begin
    replace main.return = 1 + true
    replace main.return = 7
commit
""",
        filename="repair.eve",
    )
    assert not repaired.diagnostics, repaired.diagnostics
    assert run_source(consolidate(repaired)).value == 7

    invalid = load_source(
        """\
fn main()
    return 0

begin
    replace main.return = 7
    replace main.return = 1 + true
commit
""",
        filename="invalid-final.eve",
    )
    assert invalid.revision == 1
    assert any(d.code == "E12" for d in invalid.diagnostics)
    ran = run_source(
        """\
fn main()
    return 0

begin
    replace main.return = 7
    replace main.return = 1 + true
commit
""",
        filename="invalid-final-run.eve",
    )
    assert not ran.ok
    assert ran.value != 0
    try:
        export_program(invalid)
    except ConsolidateError:
        pass
    else:
        raise AssertionError("invalid program was exported")


def test_edit_that_breaks_a_caller_is_rejected():
    loaded = load_source(BASE, filename="depend.eve")
    updated = loaded.apply_source("replace fee.return = true\n")
    assert updated.revision == loaded.revision
    assert any(d.code == "E12" for d in updated.diagnostics)
    assert _value(loaded) == 12
    prepared = prepare(updated, entry="main")
    assert not prepared.ok
    try:
        export_program(updated)
    except ConsolidateError:
        return
    raise AssertionError("dependent type error was exported")


def test_unrelated_error_does_not_block_valid_edit():
    source = """\
fn main()
    return 1

fn unfinished()
    return 1 + true
"""
    loaded = load_source(source, filename="unrelated.eve")
    updated = loaded.apply_source("replace main.return = 2\n")
    assert updated.revision != loaded.revision
    prepared = prepare(updated, entry="main")
    assert prepared.ok, prepared.diagnostics
    assert execute(prepared.executable).value == 2


def test_failed_candidate_does_not_leak_mutations():
    loaded = load_source(BASE, filename="leak.eve")
    fee_id = loaded.graph.functions["fee"].symbol_id
    candidate = begin_transaction(loaded, base=loaded.revision)
    diagnostics = apply_candidate_text(candidate, "replace missing.return = 1\n")
    assert diagnostics
    apply_candidate_text(candidate, "replace fee.return = 9\n")
    rejected = commit_transaction(loaded, candidate)
    assert rejected.revision == loaded.revision
    assert _value(loaded) == 12
    assert loaded.graph.functions["fee"].symbol_id == fee_id
    assert "return 2" in consolidate(loaded)


def test_fresh_candidate_can_repair_after_rejection():
    loaded = load_source(BASE, filename="fresh.eve")
    failed = loaded.apply_source("replace fee.return = true\n")
    assert failed.revision == loaded.revision
    repaired = loaded.apply_source("replace fee.return = 4\n")
    assert _value(repaired) == 14
    text = export_program(repaired)
    reloaded = load_source(text, filename="fresh-reload.eve")
    assert _value(reloaded) == 14
    assert export_program(reloaded) == text


def test_sibling_candidates_only_first_commit_succeeds():
    loaded = load_source(BASE, filename="siblings.eve")
    first = begin_transaction(loaded, base=loaded.revision)
    second = begin_transaction(loaded, base=loaded.revision)
    apply_candidate_text(first, "replace fee.return = 5\n")
    apply_candidate_text(second, "replace fee.return = 6\n")
    published = commit_transaction(loaded, first)
    rejected = commit_transaction(published, second)
    assert _value(published) == 15
    assert rejected.revision == published.revision
    assert any(d.code == "STALE_BASE" for d in rejected.diagnostics)


def test_stale_node_selector_is_rejected_after_publication():
    loaded = load_source(
        """\
fn main()
    xs = [1, 2, 3]
    return xs.take(2)
""",
        filename="nodes-stale.eve",
    )
    from eve.operations.walk import iter_function_exprs
    from eve.ast import nodes as ast

    node = next(
        expr
        for expr in iter_function_exprs(loaded.graph.functions["main"].decl)
        if isinstance(expr, ast.MethodCall) and expr.name == "take"
    )
    node_id = node.node_id
    revision = loaded.revision
    updated = loaded.apply_source("replace main.take.args[0] = 1\n")
    candidate = begin_transaction(updated, base=updated.revision)
    from eve.operations.transaction import apply_candidate_node

    diagnostics = apply_candidate_node(
        candidate,
        node_id,
        revision,
        ast.Call(
            span=node.span,
            callee="take",
            args=[ast.Arg(span=node.span, value=ast.IntLit(span=node.span, value=3))],
        ),
    )
    assert diagnostics
    published = commit_transaction(updated, candidate)
    assert published.revision == updated.revision


def test_realistic_edit_fail_repair_export_reload_sequence():
    loaded = load_source(BASE, filename="sequence.eve")
    snapshot = prepare(loaded, entry="main")
    assert execute(snapshot.executable).value == 12

    first = loaded.apply_source("replace fee.return = 3\n")
    assert _value(first) == 13
    failed = first.apply_source("replace main.return = 10 + true\n")
    assert failed.revision == first.revision
    assert _value(first) == 13
    repaired = first.apply_source("replace main.return = 20 + fee()\n")
    assert _value(repaired) == 23
    text = export_program(repaired)
    reloaded = load_source(text, filename="sequence-reload.eve")
    assert _value(reloaded) == 23
    assert export_program(reloaded) == text
    assert execute(snapshot.executable).value == 12


def test_forward_reference_replace_still_loads():
    source = """\
fn main()
    return 0

replace main.return = later()

fn later()
    return 4
"""
    loaded = load_source(source, filename="forward-edit.eve")
    assert not any(d.owner is None for d in loaded.diagnostics), loaded.diagnostics
    assert run_source(source, filename="forward-edit.eve").value == 4
