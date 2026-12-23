from eve.api import check_source, load_source, run_source
from eve.core.consolidate import consolidate
from eve.runtime.engine import execute, prepare


RESOLVED = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    ?formula

resolve formula
    return a + b
"""

REPLACED = RESOLVED + "\nreplace calculate.return = a * b\n"


def test_resolve_then_replace_changes_result():
    before = run_source(RESOLVED, filename="add.eve")
    after = run_source(REPLACED, filename="mul.eve")
    assert before.ok, before.diagnostics
    assert after.ok, after.diagnostics
    assert before.value == 10
    assert after.value == 24


def test_unresolved_hole_fails_with_localized_diagnostic():
    source = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    ?formula
"""
    result = run_source(source, filename="hole.eve")
    assert not result.ok
    assert any(d.code == "E11" and d.span is not None for d in result.diagnostics)


def test_independent_function_runs_when_other_hole_is_unreachable():
    source = """\
fn main()
    return 4

fn pending()
    ?later
"""
    ran = run_source(source, filename="partial.eve")
    assert ran.ok, ran.diagnostics
    assert ran.value == 4
    checked = check_source(source, filename="partial.eve")
    assert not checked.ok


def test_resolve_unknown_hole_is_rejected():
    source = RESOLVED + "\nresolve missing\n    return 1\n"
    result = run_source(source, filename="missing-hole.eve")
    assert not result.ok
    assert any(d.code == "E15" for d in result.diagnostics)


def test_resolve_twice_is_rejected():
    source = REPLACED + "\nresolve formula\n    return 0\n"
    result = run_source(source, filename="twice.eve")
    assert not result.ok
    assert any(d.code == "E15" for d in result.diagnostics)


def test_replace_before_declaration_is_rejected():
    source = """\
replace calculate.return = a * b

fn main()
    return calculate(6, 4)

fn calculate(a, b)
    return a + b
"""
    result = run_source(source, filename="early.eve")
    assert not result.ok
    assert any(d.code == "E18" for d in result.diagnostics)


def test_ambiguous_return_replace_is_rejected():
    source = """\
fn main()
    return choose(true)

fn choose(flag)
    if flag
        return 1
    return 2

replace choose.return = 3
"""
    loaded = load_source(source, filename="ambig.eve")
    assert any(d.code == "E17" for d in loaded.diagnostics)


def test_function_identity_survives_resolve_and_replace():
    first = load_source(RESOLVED, filename="id.eve")
    second = load_source(REPLACED, filename="id.eve")
    assert first.graph.functions["calculate"].symbol_id == second.graph.functions["calculate"].symbol_id
    assert first.revision != second.revision


def test_prepared_snapshot_keeps_old_revision_after_replace():
    loaded = load_source(RESOLVED, filename="snap.eve")
    old = prepare(loaded, entry="main")
    assert old.ok, old.diagnostics
    updated = loaded.apply_source("replace calculate.return = a * b\n")
    new = prepare(updated, entry="main")
    assert new.ok, new.diagnostics
    first = execute(old.executable)
    second = execute(new.executable)
    assert first.ok and first.value == 10
    assert second.ok and second.value == 24
    again = execute(old.executable)
    assert again.ok and again.value == 10


def test_consolidate_reload_preserves_result():
    loaded = load_source(REPLACED, filename="cons.eve")
    text = consolidate(loaded)
    assert "resolve" not in text
    assert "replace" not in text
    assert "?formula" not in text
    result = run_source(text, filename="reloaded.eve")
    assert result.ok, result.diagnostics
    assert result.value == 24


def test_failed_apply_preserves_previous_revision():
    loaded = load_source(RESOLVED, filename="keep.eve")
    failed = loaded.apply_source("replace missing.return = 1\n")
    assert failed.diagnostics
    kept = run_source(RESOLVED, filename="keep.eve")
    prepared = prepare(failed, entry="main")
    assert kept.ok and kept.value == 10
    assert not prepared.ok
    still = prepare(loaded, entry="main")
    assert still.ok
    assert execute(still.executable).value == 10


def test_block_hole_rejects_expression_resolve():
    source = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    ?formula

resolve formula = a + b
"""
    result = run_source(source, filename="expr-hole.eve")
    assert not result.ok
    assert any(d.code == "E19" for d in result.diagnostics)


def test_nested_hole_can_be_resolved():
    source = """\
fn main()
    return pick(true)

fn pick(flag)
    if flag
        ?branch
    return 0

resolve branch
    return 1
"""
    loaded = load_source(source, filename="nested-hole.eve")
    assert not any(d.code == "E15" for d in loaded.diagnostics)
    assert loaded.functions["pick"].has_hole is False
    ran = run_source(source, filename="nested-hole.eve")
    assert ran.ok, ran.diagnostics
    assert ran.value == 1


def test_in_memory_replace_preserves_function_identity():
    loaded = load_source(RESOLVED, filename="id-mem.eve")
    updated = loaded.apply_source("replace calculate.return = a * b\n")
    assert loaded.graph.functions["calculate"].symbol_id == updated.graph.functions["calculate"].symbol_id


def test_invalid_edit_is_not_treated_as_an_independent_hole():
    source = """\
fn main()
    return 4

fn pending()
    ?later

resolve missing
    return 1
"""
    ran = run_source(source, filename="mixed.eve")
    checked = check_source(source, filename="mixed.eve")
    assert not ran.ok
    assert not checked.ok
    assert any(d.code == "E15" for d in ran.diagnostics)
    hole_only = """\
fn main()
    return 4

fn pending()
    ?later
"""
    ran_hole = run_source(hole_only, filename="hole-only.eve")
    checked_hole = check_source(hole_only, filename="hole-only.eve")
    assert ran_hole.ok and ran_hole.value == 4
    assert not checked_hole.ok
    assert any(d.code == "E11" for d in checked_hole.diagnostics)


def test_five_stages_of_first_example():
    stage_main = "fn main()\n    return calculate(6, 4)\n"
    stage_hole = stage_main + "\nfn calculate(a, b)\n    ?formula\n"
    stage_resolve = stage_hole + "\nresolve formula\n    return a + b\n"
    stage_replace = stage_resolve + "\nreplace calculate.return = a * b\n"

    pending = load_source(stage_main, filename="s1.eve")
    assert "calculate" in pending.pending_references
    ran = run_source(stage_main, filename="s1.eve")
    assert not ran.ok

    hole = run_source(stage_hole, filename="s2.eve")
    assert not hole.ok
    assert any(d.code == "E11" for d in hole.diagnostics)

    added = run_source(stage_resolve, filename="s3.eve")
    assert added.ok and added.value == 10

    multiplied = run_source(stage_replace, filename="s4.eve")
    assert multiplied.ok and multiplied.value == 24

    consolidated = consolidate(load_source(stage_replace, filename="s4.eve"))
    reloaded = run_source(consolidated, filename="s5.eve")
    assert reloaded.ok and reloaded.value == 24
