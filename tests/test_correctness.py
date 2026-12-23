from eve.api import check_source, run_source
from eve.runtime.engine import Limits


def min_steps(source: str, ceiling: int = 5000) -> int:
    for steps in range(1, ceiling + 1):
        result = run_source(source, limits=Limits(max_steps=steps, max_depth=32))
        if result.ok:
            return steps
    raise AssertionError(f"program did not finish within {ceiling} steps")


def test_user_identifier_return_slot_is_an_ordinary_local():
    source = """\
fn main()
    __return__ = 1
    return true
"""
    checked = check_source(source, filename="return-local.eve")
    result = run_source(source, filename="return-local.eve")
    assert checked.ok, checked.diagnostics
    assert result.ok, result.diagnostics
    assert result.value is True


def test_user_parameter_named_like_internal_return_slot():
    source = """\
fn main()
    return ident(7)

fn ident(__return__: Int)
    return __return__
"""
    checked = check_source(source, filename="return-param.eve")
    result = run_source(source, filename="return-param.eve")
    assert checked.ok, checked.diagnostics
    assert result.ok, result.diagnostics
    assert result.value == 7


def test_return_slot_name_can_hold_bool_and_drive_control_flow():
    source = """\
fn main()
    return pick()

fn pick()
    __return__ = true
    if __return__
        return 1
    return 0
"""
    result = run_source(source, filename="return-bool.eve")
    assert result.ok, result.diagnostics
    assert result.value == 1


def test_other_dunder_identifiers_remain_valid():
    source = """\
fn main()
    __init__ = 3
    return __init__ + 1
"""
    result = run_source(source, filename="dunder.eve")
    assert result.ok, result.diagnostics
    assert result.value == 4


def test_aggregates_consume_budget_per_examined_element():
    short = "fn main()\n    return [1].sum()\n"
    long = "fn main()\n    return [1, 2, 3, 4, 5, 6, 7, 8].sum()\n"
    short_steps = min_steps(short)
    long_steps = min_steps(long)
    assert long_steps > short_steps
    exhausted = run_source(long, limits=Limits(max_steps=long_steps - 1, max_depth=32))
    assert not exhausted.ok
    assert exhausted.diagnostics[0].code == "E21"
    ok = run_source(long, limits=Limits(max_steps=long_steps, max_depth=32))
    assert ok.ok, ok.diagnostics
    assert ok.value == 36


def test_any_and_all_short_circuit_budget():
    any_early = "fn main()\n    return [true, false, false, false, false].any()\n"
    any_late = "fn main()\n    return [false, false, false, false, true].any()\n"
    all_early = "fn main()\n    return [false, true, true, true, true].all()\n"
    all_late = "fn main()\n    return [true, true, true, true, false].all()\n"
    assert min_steps(any_early) < min_steps(any_late)
    assert min_steps(all_early) < min_steps(all_late)
    assert run_source(any_early).value is True
    assert run_source(all_early).value is False


def test_empty_aggregates_do_not_require_element_steps():
    summed = run_source(
        "fn main()\n    return ints().sum()\n\nfn ints()\n    return [1].take(0)\n",
        filename="sum-empty-budget.eve",
    )
    any_empty = run_source(
        "fn main()\n    return flags().any()\n\nfn flags()\n    return [true].take(0)\n",
        filename="any-empty-budget.eve",
    )
    all_empty = run_source(
        "fn main()\n    return flags().all()\n\nfn flags()\n    return [false].take(0)\n",
        filename="all-empty-budget.eve",
    )
    assert summed.ok and summed.value == 0
    assert any_empty.ok and any_empty.value is False
    assert all_empty.ok and all_empty.value is True


def test_large_sum_fails_when_budget_cannot_cover_the_walk():
    source = """\
fn main()
    xs = []
    i = 0
    while i < 40
        xs = xs.append(1)
        i = i + 1
    return xs.sum()
"""
    generous = run_source(source, filename="sum-walk.eve")
    assert generous.ok, generous.diagnostics
    assert generous.value == 40
    construction = """\
fn main()
    xs = []
    i = 0
    while i < 40
        xs = xs.append(1)
        i = i + 1
    return xs.len
"""
    build_steps = min_steps(construction)
    sum_steps = min_steps(source)
    assert sum_steps > build_steps
    failed = run_source(source, filename="sum-walk.eve", limits=Limits(max_steps=sum_steps - 1, max_depth=32))
    assert not failed.ok
    assert failed.diagnostics[0].code == "E21"
