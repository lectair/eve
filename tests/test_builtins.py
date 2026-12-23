from eve.api import check_source, run_source


def test_min_max_abs_on_ints():
    source = """\
fn main()
    return [min(3, 8), max(3, 8), abs(-4), abs(4)]
"""
    result = run_source(source, filename="scalar.eve")
    assert result.ok, result.diagnostics
    assert result.value == [3, 8, 4, 4]


def test_scalar_builtins_reject_bool_and_bad_arity():
    bad_type = check_source("fn main()\n    return min(true, 1)\n", filename="min-bool.eve")
    bad_arity = check_source("fn main()\n    return abs(1, 2)\n", filename="abs-arity.eve")
    assert not bad_type.ok
    assert any(d.code == "E12" for d in bad_type.diagnostics)
    assert not bad_arity.ok
    assert any(d.code == "E05" for d in bad_arity.diagnostics)


def test_user_function_takes_priority_over_builtin():
    source = """\
fn main()
    return min(1, 9)

fn min(a, b)
    return a + b
"""
    result = run_source(source, filename="min-user.eve")
    assert result.ok, result.diagnostics
    assert result.value == 10


def test_large_integers_keep_arbitrary_precision():
    source = """\
fn main()
    n = 100000000000000000000
    return [abs(-n), max(n, 1), [n, 2].sum()]
"""
    result = run_source(source, filename="bigint.eve")
    assert result.ok, result.diagnostics
    assert result.value == [100000000000000000000, 100000000000000000000, 100000000000000000002]


def test_sum_any_all_and_empty_contextual_types():
    summed = run_source("fn main()\n    return ints().sum()\n\nfn ints()\n    return [1].take(0)\n", filename="sum-empty.eve")
    any_empty = run_source("fn main()\n    return flags().any()\n\nfn flags()\n    return [true].take(0)\n", filename="any-empty.eve")
    all_empty = run_source("fn main()\n    return flags().all()\n\nfn flags()\n    return [false].take(0)\n", filename="all-empty.eve")
    assert summed.ok, summed.diagnostics
    assert any_empty.ok, any_empty.diagnostics
    assert all_empty.ok, all_empty.diagnostics
    assert summed.value == 0
    assert any_empty.value is False
    assert all_empty.value is True


def test_aggregation_after_filter_and_map():
    source = """\
fn main()
    return total([
        User(active: true, score: 4),
        User(active: false, score: 9),
        User(active: true, score: 6)
    ])

fn total(users:User[])
    return users.filter(.active).map(.score).sum()

User(active:Bool, score:Int)
"""
    result = run_source(source, filename="agg-chain.eve")
    assert result.ok, result.diagnostics
    assert result.value == 10


def test_sum_rejects_bool_list():
    result = check_source("fn main()\n    return [true, false].sum()\n", filename="sum-bool.eve")
    assert not result.ok
    assert any(d.code == "E12" for d in result.diagnostics)


def test_any_and_all_on_bool_lists():
    source = """\
fn main()
    return [ [false, true].any(), [true, true].all(), [true, false].all() ]
"""
    result = run_source(source, filename="any-all.eve")
    assert result.ok, result.diagnostics
    assert result.value == [True, True, False]
