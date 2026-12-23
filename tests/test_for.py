from eve.api import check_source, load_source, run_source
from eve.runtime.engine import Limits


def test_for_sums_and_infers_element_type():
    source = """\
fn main()
    return total([1, 2, 3])

fn total(values:Int[])
    result = 0
    for value in values
        result = result + value
    return result
"""
    result = run_source(source, filename="for-sum.eve")
    assert result.ok, result.diagnostics
    assert result.value == 6


def test_empty_list_runs_zero_iterations():
    source = """\
fn main()
    return total(empty())

fn empty()
    return [1].take(0)

fn total(values:Int[])
    result = 0
    for value in values
        result = result + value
    return result
"""
    result = run_source(source, filename="for-empty.eve")
    assert result.ok, result.diagnostics
    assert result.value == 0


def test_loop_binding_does_not_leak():
    source = """\
fn main()
    for value in [1, 2]
        n = value
    return value
"""
    result = check_source(source, filename="for-leak.eve")
    assert not result.ok
    assert any(d.code == "E03" for d in result.diagnostics)


def test_loop_variable_cannot_shadow_parameter():
    source = """\
fn main()
    return pick(4)

fn pick(value)
    for value in [1, 2]
        n = value
    return value
"""
    result = check_source(source, filename="for-shadow.eve")
    assert not result.ok
    assert any(d.code == "E02" for d in result.diagnostics)


def test_reassigning_source_list_does_not_change_iteration():
    source = """\
fn main()
    values = [1, 2, 3]
    total = 0
    for value in values
        values = [9]
        total = total + value
    return total
"""
    result = run_source(source, filename="for-snapshot.eve")
    assert result.ok, result.diagnostics
    assert result.value == 6


def test_nested_loops_records_and_return():
    source = """\
fn main()
    return first_active([
        [User(id: 1, active: false), User(id: 2, active: true)],
        [User(id: 3, active: true)]
    ])

fn first_active(groups:User[][])
    for group in groups
        for user in group
            if user.active
                return user.id
    return 0

User(id:Int, active:Bool)
"""
    result = run_source(source, filename="for-nested.eve")
    assert result.ok, result.diagnostics
    assert result.value == 2


def test_for_rejects_non_list():
    result = check_source("fn main()\n    for value in 3\n        return value\n    return 0\n", filename="for-int.eve")
    assert not result.ok
    assert any(d.code == "E12" for d in result.diagnostics)


def test_hole_inside_for_can_be_resolved():
    source = """\
fn main()
    return total([2, 3])

fn total(values:Int[])
    result = 0
    for value in values
        ?step
    return result

resolve step
    result = result + value
"""
    loaded = load_source(source, filename="for-hole.eve")
    assert loaded.functions["total"].has_hole is False
    ran = run_source(source, filename="for-hole.eve")
    assert ran.ok, ran.diagnostics
    assert ran.value == 5


def test_replace_inside_for_and_ambiguous_targets():
    source = """\
fn main()
    return bump([1, 2])

fn bump(values:Int[])
    result = 0
    for value in values
        result = add(result, value)
    return result

fn add(a, b)
    return a + b
"""
    loaded = load_source(source, filename="for-replace.eve")
    updated = loaded.apply_source("replace bump.add = add(result, 1)\n")
    assert not updated.diagnostics
    from eve.runtime.engine import execute, prepare

    prepared = prepare(updated, entry="main")
    assert prepared.ok, prepared.diagnostics
    assert execute(prepared.executable).value == 2

    ambiguous = """\
fn main()
    return bump([1])

fn bump(values:Int[])
    result = 0
    for value in values
        result = add(result, value)
        result = add(result, value)
    return result

fn add(a, b)
    return a + b

replace bump.add = add(result, 1)
"""
    failed = load_source(ambiguous, filename="for-ambig.eve")
    assert any(d.code == "E17" for d in failed.diagnostics)


def test_for_respects_step_limit():
    source = """\
fn main()
    total = 0
    for value in [1, 2, 3, 4, 5]
        total = total + value
    return total
"""
    result = run_source(source, filename="for-limit.eve", limits=Limits(max_steps=8, max_depth=8))
    assert not result.ok
    assert any(d.code == "E21" for d in result.diagnostics)
