from eve.api import check_source, load_source, run_source
from eve.runtime.engine import Limits, execute, prepare


def test_fibonacci_matches_acceptance_inputs():
    expected = {
        -1: [],
        0: [],
        1: [0],
        2: [0, 1],
        10: [0, 1, 1, 2, 3, 5, 8, 13, 21, 34],
    }
    for n, value in expected.items():
        source = f"""\
fn main()
    return fibonacci({n})

fn fibonacci(n)
    if n <= 0
        return []
    seq = [0, 1]
    while seq.len < n
        seq = seq.append(seq[-1] + seq[-2])
    return seq.take(n)
"""
        result = run_source(source, filename=f"fib-{n}.eve")
        assert result.ok, result.diagnostics
        assert result.value == value


def test_incompatible_addition_is_rejected():
    result = run_source('fn main()\n    return 1 + "a"\n', filename="mix.eve")
    assert not result.ok
    assert any(d.code == "E12" for d in result.diagnostics)


def test_empty_list_without_context_requires_annotation():
    result = check_source("fn main()\n    return []\n", filename="empty.eve")
    assert not result.ok
    assert any(d.code == "E24" for d in result.diagnostics)


def test_branch_local_is_undefined_after_if():
    source = """\
fn main()
    if true
        n = 1
    return n
"""
    result = check_source(source, filename="branch.eve")
    assert not result.ok
    assert any(d.code == "E03" for d in result.diagnostics)


def test_named_arguments_and_record_fields():
    source = """\
fn main()
    user = User(name: "ada", id: 7, active: true)
    return user.id

User(id:Int, name:Str, active:Bool)
"""
    result = run_source(source, filename="named.eve")
    assert result.ok, result.diagnostics
    assert result.value == 7


def test_invalid_field_access_is_rejected():
    source = """\
fn main()
    return User(id: 1).missing

User(id:Int)
"""
    result = check_source(source, filename="field.eve")
    assert not result.ok
    assert any(d.code == "E25" for d in result.diagnostics)


def test_implicit_field_outside_collection_is_rejected():
    source = """\
fn main()
    return .score
"""
    result = check_source(source, filename="implicit.eve")
    assert not result.ok
    assert any(d.code == "E27" for d in result.diagnostics)


def test_nested_arithmetic_and_comparisons():
    source = """\
fn main()
    return (1 + 2) * (8 - 3) == 15
"""
    result = run_source(source, filename="nested.eve")
    assert result.ok, result.diagnostics
    assert result.value is True


def test_edit_that_changes_inferred_type_is_rejected():
    source = """\
fn main()
    return identity(3) + 1

fn identity(x)
    return x
"""
    loaded = load_source(source, filename="edit-type.eve")
    prepared = prepare(loaded, entry="main")
    assert prepared.ok, prepared.diagnostics
    updated = loaded.apply_source('replace identity.return = "no"\n')
    assert any(d.code == "E12" for d in updated.diagnostics)
    old = execute(prepared.executable)
    assert old.ok and old.value == 4
    assert not prepare(updated, entry="main").ok


def test_while_may_run_zero_times():
    source = """\
fn main()
    n = 0
    while n > 0
        n = n - 1
    return n
"""
    result = run_source(source, filename="while-zero.eve")
    assert result.ok, result.diagnostics
    assert result.value == 0


def test_infinite_loop_hits_step_limit():
    source = """\
fn main()
    while true
        n = 1
    return 0
"""
    result = run_source(source, filename="spin.eve", limits=Limits(max_steps=50, max_depth=8))
    assert not result.ok
    assert any(d.code == "E21" for d in result.diagnostics)


def test_missing_return_is_rejected():
    source = """\
fn main()
    n = 1
"""
    result = check_source(source, filename="noret.eve")
    assert not result.ok
    assert any(d.code == "E23" for d in result.diagnostics)


def test_previous_snapshot_survives_type_changing_edit():
    source = """\
fn main()
    return pair()

fn pair()
    return [1, 2]
"""
    loaded = load_source(source, filename="snap-type.eve")
    old = prepare(loaded, entry="main")
    assert old.ok, old.diagnostics
    updated = loaded.apply_source('replace pair.return = ["a"]\n')
    new = prepare(updated, entry="main")
    assert new.ok, new.diagnostics
    first = execute(old.executable)
    second = execute(new.executable)
    assert first.ok and first.value == [1, 2]
    assert second.ok and second.value == ["a"]
    again = execute(old.executable)
    assert again.ok and again.value == [1, 2]
