from eve.api import check_source, run_source
from eve.core.resolve import resolve_source
from eve.runtime.engine import Limits, execute, prepare


CONSOLIDATED = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    return a * b
"""


def test_consolidated_forward_references_return_product():
    result = run_source(CONSOLIDATED, filename="calculate.eve")
    assert result.ok, result.diagnostics
    assert result.value == 24


def test_renamed_functions_and_different_inputs_are_not_hardcoded():
    source = """\
fn main()
    return combine(7, 3)

fn combine(x, y)
    return x * y
"""
    result = run_source(source, filename="combine.eve")
    assert result.ok, result.diagnostics
    assert result.value == 21


def test_addition_and_unary_minus():
    source = """\
fn main()
    return negate(4) + 1

fn negate(n)
    return -n
"""
    result = run_source(source, filename="negate.eve")
    assert result.ok, result.diagnostics
    assert result.value == -3


def test_undefined_function_is_a_localized_error():
    source = """\
fn main()
    return missing(1)
"""
    checked = check_source(source, filename="missing.eve")
    assert not checked.ok
    assert any(d.code == "E03" for d in checked.diagnostics)
    ran = run_source(source, filename="missing.eve")
    assert not ran.ok


def test_check_does_not_execute():
    source = """\
fn main()
    return 1 // 0
"""
    checked = check_source(source, filename="div.eve")
    assert checked.ok, checked.diagnostics
    ran = run_source(source, filename="div.eve")
    assert not ran.ok
    assert any(d.code == "E20" for d in ran.diagnostics)


def test_independent_executions_do_not_share_state():
    source = """\
fn main()
    return add(2, 3)

fn add(a, b)
    return a + b
"""
    first = run_source(source, filename="add.eve")
    second = run_source(source, filename="add.eve")
    assert first.ok and second.ok
    assert first.value == 5
    assert second.value == 5
    assert first.state_id != second.state_id


def test_nested_calls_use_independent_frames():
    nested = """\
fn main()
    return outer(3)

fn outer(n)
    return inner(n, 2)

fn inner(a, b)
    return a * b
"""
    result = run_source(nested, filename="nested.eve")
    assert result.ok, result.diagnostics
    assert result.value == 6


def test_arity_mismatch_is_rejected():
    source = """\
fn main()
    return calculate(6)

fn calculate(a, b)
    return a * b
"""
    result = run_source(source, filename="arity.eve")
    assert not result.ok
    assert any(d.code == "E05" for d in result.diagnostics)


def test_hole_blocks_execution_with_localized_diagnostic():
    source = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    ?formula
"""
    result = run_source(source, filename="hole.eve")
    assert not result.ok
    assert any(d.code == "E11" for d in result.diagnostics)


def test_unrelated_complete_function_can_run_when_other_hole_is_unreachable():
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
    assert any(d.code == "E11" for d in checked.diagnostics)


def test_integer_floor_division_and_remainder():
    floor = run_source("fn main()\n    return (-5) // 2\n", filename="floor.eve")
    rem = run_source("fn main()\n    return (-5) % 2\n", filename="rem.eve")
    assert floor.ok and floor.value == -3
    assert rem.ok and rem.value == 1


def test_bool_is_not_coerced_to_int():
    result = run_source("fn main()\n    return true + 1\n", filename="bool.eve")
    assert not result.ok
    assert any(d.code == "E12" for d in result.diagnostics)


def test_local_assignment_and_compact_functions():
    source = """\
double(x) = x * 2

fn main()
    n = 5
    return double(n)
"""
    result = run_source(source, filename="compact.eve")
    assert result.ok, result.diagnostics
    assert result.value == 10


def test_check_allows_module_without_main():
    checked = check_source("fn helper()\n    return 1\n", filename="helper.eve")
    assert checked.ok, checked.diagnostics
    ran = run_source("fn helper()\n    return 1\n", filename="helper.eve")
    assert not ran.ok
    assert any(d.code == "E10" for d in ran.diagnostics)


def test_depth_limit_is_an_explicit_runtime_error():
    source = """\
fn main()
    return loop(1)

fn loop(n)
    if n < 0
        return 0
    return loop(n + 1)
"""
    result = run_source(source, filename="loop.eve", limits=Limits(max_depth=8, max_steps=10_000))
    assert not result.ok
    assert any(d.code == "E22" for d in result.diagnostics)


def test_prepared_snapshots_execute_independently():
    program = resolve_source(CONSOLIDATED, filename="calculate.eve")
    first = prepare(program, entry="main")
    second = prepare(program, entry="main")
    assert first.ok and second.ok
    a = execute(first.executable)
    b = execute(second.executable)
    assert a.ok and b.ok
    assert a.value == 24
    assert b.value == 24
    assert a.state_id != b.state_id
    assert first.executable.snapshot_id != second.executable.snapshot_id
