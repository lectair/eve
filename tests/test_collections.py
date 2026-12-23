from eve.api import check_source, run_source


USERS = """\
User(id:Int, name:Str, score:Int, active:Bool)
"""


def ranking_program(users_expr: str, take: int = 10) -> str:
    return f"""\
fn main()
    return ranking({users_expr})

fn ranking(users:User[])
    return users.filter(.active).sort(.score, desc).take({take})

{USERS}
"""


def test_ranking_orders_active_scores_and_skips_inactive():
    source = ranking_program(
        """[
        User(id: 1, name: "ada", score: 5, active: true),
        User(id: 2, name: "bea", score: 9, active: true),
        User(id: 3, name: "cid", score: 12, active: false)
    ]"""
    )
    result = run_source(source, filename="rank.eve")
    assert result.ok, result.diagnostics
    assert [row["score"] for row in result.value] == [9, 5]
    assert [row["name"] for row in result.value] == ["bea", "ada"]


def test_ranking_is_stable_for_ties():
    source = ranking_program(
        """[
        User(id: 1, name: "ada", score: 7, active: true),
        User(id: 2, name: "bea", score: 7, active: true),
        User(id: 3, name: "cid", score: 9, active: true)
    ]"""
    )
    result = run_source(source, filename="ties.eve")
    assert result.ok, result.diagnostics
    assert [row["id"] for row in result.value] == [3, 1, 2]


def test_ranking_limit_keeps_twenty_of_twenty_one():
    rows = ",\n        ".join(
        f'User(id: {i}, name: "u{i}", score: {i}, active: true)' for i in range(1, 22)
    )
    source = ranking_program(f"[\n        {rows}\n    ]", take=20)
    result = run_source(source, filename="limit.eve")
    assert result.ok, result.diagnostics
    assert len(result.value) == 20
    assert result.value[0]["score"] == 21
    assert result.value[-1]["score"] == 2


def test_homonym_record_keeps_its_own_score_field():
    source = """\
fn main()
    other = Other(score: 4)
    ranked = ranking([
        User(id: 1, name: "ada", score: 5, active: true),
        User(id: 2, name: "bea", score: 9, active: true)
    ])
    return [other.score, ranked[0].score]

fn ranking(users:User[])
    return users.filter(.active).sort(.score, desc).take(10)

User(id:Int, name:Str, score:Int, active:Bool)
Other(score:Int)
"""
    result = run_source(source, filename="homonym.eve")
    assert result.ok, result.diagnostics
    assert result.value == [4, 9]


def test_empty_list_operations():
    source = """\
fn main()
    return empty_ops([1].take(0))

fn empty_ops(xs:Int[])
    return [xs.len, xs.take(3).len, xs.append(1).len]
"""
    result = run_source(source, filename="empty-ops.eve")
    assert result.ok, result.diagnostics
    assert result.value == [0, 0, 1]


def test_filter_requires_bool():
    source = """\
fn main()
    return [1, 2].filter(.len)
"""
    result = check_source(source, filename="filter-type.eve")
    assert not result.ok
    assert any(d.code in {"E12", "E25"} for d in result.diagnostics)


def test_map_projects_fields():
    source = """\
fn main()
    return [User(id: 1, score: 4), User(id: 2, score: 8)].map(.score)

User(id:Int, score:Int)
"""
    result = run_source(source, filename="map.eve")
    assert result.ok, result.diagnostics
    assert result.value == [4, 8]


def test_negative_index_and_out_of_range():
    ok = run_source("fn main()\n    return [4, 5, 6][-1]\n", filename="neg.eve")
    bad = run_source("fn main()\n    return [4, 5, 6][3]\n", filename="range.eve")
    assert ok.ok and ok.value == 6
    assert not bad.ok
    assert any(d.code == "E26" for d in bad.diagnostics)


def test_take_clamps_to_bounds():
    low = run_source("fn main()\n    return [1, 2].take(-3)\n", filename="take-low.eve")
    high = run_source("fn main()\n    return [1, 2].take(9)\n", filename="take-high.eve")
    assert low.ok and low.value == []
    assert high.ok and high.value == [1, 2]


def test_sort_defaults_to_ascending_and_is_stable():
    source = """\
fn main()
    return [
        Item(id: 1, score: 3),
        Item(id: 2, score: 1),
        Item(id: 3, score: 2),
        Item(id: 4, score: 1)
    ].sort(.score)

Item(id:Int, score:Int)
"""
    result = run_source(source, filename="sort-asc.eve")
    assert result.ok, result.diagnostics
    assert [row["id"] for row in result.value] == [2, 4, 3, 1]


def test_incompatible_list_elements_are_rejected():
    result = check_source('fn main()\n    return [1, "a"]\n', filename="mix-list.eve")
    assert not result.ok
    assert any(d.code == "E12" for d in result.diagnostics)


def test_append_does_not_mutate_original():
    source = """\
fn main()
    xs = [1]
    ys = xs.append(2)
    return [xs.len, ys.len]
"""
    result = run_source(source, filename="append.eve")
    assert result.ok, result.diagnostics
    assert result.value == [1, 2]
