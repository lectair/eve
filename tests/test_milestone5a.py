import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from eve.api import (
    begin_transaction,
    check_source,
    commit_transaction,
    export_source,
    load_source,
    run_source,
)
from eve.core.consolidate import ConsolidateError, consolidate, export_program
from eve.operations.apply import apply_node_replace
from eve.operations.transaction import apply_candidate_node, apply_candidate_text
from eve.operations.walk import iter_function_exprs
from eve.runtime.engine import execute, prepare
from eve.ast import nodes as ast


RANKING = """\
fn ranking(users:User[])
    return users.filter(.active).sort(.score).take(10)

User(id:Int, name:Str, score:Int, active:Bool)
"""

RANKING_TX = RANKING + """
begin
    replace ranking.sort = sort(.score, desc)
    replace ranking.take = take(20)
    rename User.score -> points
commit
"""

NORMALIZE = """\
Row(active:Bool, score:Int)

fn normalize(rows:Row[])
    valid = rows.filter(.active)
    return valid.take(10)
"""

NORMALIZE_EDIT = NORMALIZE + """
insert normalize.after(valid)
    ordered = valid.sort(.score, desc)

replace normalize.return = ordered.take(20)
"""


def _users(count_active: int, extra_inactive: bool = True):
    rows = []
    for index in range(count_active):
        rows.append(
            {
                "id": index + 1,
                "name": f"u{index}",
                "score": 5 if index % 2 == 0 else 9,
                "active": True,
            }
        )
    if extra_inactive:
        rows.append({"id": 99, "name": "idle", "score": 12, "active": False})
    return rows


def test_a05_ranking_transaction_updates_selector_and_limit():
    loaded = load_source(RANKING_TX, filename="ranking-tx.eve")
    assert not loaded.diagnostics, loaded.diagnostics
    text = consolidate(loaded)
    assert "users.filter(.active).sort(.points, desc).take(20)" in text
    assert "score" not in text
    program = load_source(
        """\
fn main()
    return ranking([
        User(id: 1, name: "ada", points: 5, active: true),
        User(id: 2, name: "bea", points: 9, active: true),
        User(id: 3, name: "cid", points: 12, active: false)
    ])

"""
        + text,
        filename="ranking-run.eve",
    )
    prepared = prepare(program, entry="main")
    assert prepared.ok, prepared.diagnostics
    result = execute(prepared.executable)
    assert result.ok, result.diagnostics
    assert [row["name"] for row in result.value] == ["bea", "ada"]


def test_a05_homonym_field_and_stable_ties_and_limit():
    source = """\
User(id:Int, name:Str, score:Int, active:Bool)
Other(score:Int)

fn main()
    return ranking(users())

fn users()
    return [
        User(id: 1, name: "ada", score: 9, active: true),
        User(id: 2, name: "bea", score: 9, active: true),
        User(id: 3, name: "cid", score: 12, active: false)
    ]

fn ranking(users:User[])
    return users.filter(.active).sort(.score, desc).take(20)

fn leftover(item:Other)
    return item.score

begin
    replace ranking.take = take(20)
    rename User.score -> points
commit
"""
    loaded = load_source(source, filename="homonym.eve")
    assert not loaded.diagnostics, loaded.diagnostics
    text = consolidate(loaded)
    assert "Other(score:Int)" in text
    assert "return item.score" in text
    assert "User(id:Int, name:Str, points:Int, active:Bool)" in text
    declarations = text.split("fn main()", 1)[0] + "fn ranking" + text.split("fn ranking", 1)[1]
    many = """\
fn main()
    rows = []
    i = 0
    while i < 21
        rows = rows.append(User(id: i, name: "n", points: 3, active: true))
        i = i + 1
    return ranking(rows).len

""" + declarations
    ran = run_source(many, filename="limit.eve")
    assert ran.ok, ran.diagnostics
    assert ran.value == 20
    ties = run_source(
        """\
fn main()
    return ranking([
        User(id: 1, name: "ada", points: 9, active: true),
        User(id: 2, name: "bea", points: 9, active: true)
    ])

"""
        + declarations,
        filename="ties.eve",
    )
    assert ties.ok, ties.diagnostics
    assert [row["name"] for row in ties.value] == ["ada", "bea"]


def test_a06_rename_conflict_rolls_back_the_whole_transaction():
    source = RANKING + """
begin
    replace ranking.sort = sort(.score, desc)
    replace ranking.take = take(20)
    rename User.score -> name
commit
"""
    loaded = load_source(source, filename="conflict.eve")
    assert any(d.code == "E02" for d in loaded.diagnostics)
    assert [field.name for field in loaded.records["User"].fields] == [
        "id",
        "name",
        "score",
        "active",
    ]
    methods = [
        expr.name
        for expr in iter_function_exprs(loaded.graph.functions["ranking"].decl)
        if isinstance(expr, ast.MethodCall) and expr.args is not None
    ]
    take = next(
        expr
        for expr in iter_function_exprs(loaded.graph.functions["ranking"].decl)
        if isinstance(expr, ast.MethodCall) and expr.name == "take"
    )
    sort = next(
        expr
        for expr in iter_function_exprs(loaded.graph.functions["ranking"].decl)
        if isinstance(expr, ast.MethodCall) and expr.name == "sort"
    )
    assert take.args[0].value.value == 10
    assert isinstance(sort.args[0].value, ast.ImplicitField)
    assert sort.args[0].value.name == "score"
    assert loaded.revision == 1
    assert "sort" in methods


def test_failed_first_operation_rolls_back_later_inserts():
    source = NORMALIZE + """
begin
    replace normalize.missing = take(1)
    insert normalize.after(valid)
        ordered = valid.sort(.score, desc)
commit
"""
    loaded = load_source(source, filename="early-fail.eve")
    assert loaded.diagnostics
    text_fields = [
        stmt.name
        for stmt in loaded.graph.functions["normalize"].decl.body.statements
        if isinstance(stmt, ast.Assign)
    ]
    assert text_fields == ["valid"]


def test_failed_last_operation_rolls_back_inserts():
    source = NORMALIZE + """
begin
    insert normalize.after(valid)
        ordered = valid.sort(.score, desc)
    replace normalize.absent = take(1)
commit
"""
    loaded = load_source(source, filename="late-fail.eve")
    assert loaded.diagnostics
    assigns = [
        stmt.name
        for stmt in loaded.graph.functions["normalize"].decl.body.statements
        if isinstance(stmt, ast.Assign)
    ]
    assert assigns == ["valid"]


def test_a07_insert_and_limit_one_keeps_best_row():
    loaded = load_source(NORMALIZE_EDIT, filename="normalize.eve")
    assert not loaded.diagnostics, loaded.diagnostics
    limited = loaded.apply_source("replace normalize.take.args[0] = 1\n")
    assert not any(d.owner is None for d in limited.diagnostics), limited.diagnostics
    text = consolidate(limited)
    source = """\
fn main()
    return normalize([
        Row(active: true, score: 5),
        Row(active: true, score: 9),
        Row(active: false, score: 12)
    ])

""" + text
    full = run_source(
        """\
fn main()
    return normalize([
        Row(active: true, score: 5),
        Row(active: true, score: 9),
        Row(active: false, score: 12)
    ])

"""
        + consolidate(loaded),
        filename="normalize-full.eve",
    )
    assert full.ok, full.diagnostics
    assert [row["score"] for row in full.value] == [9, 5]
    one = run_source(source, filename="normalize-one.eve")
    assert one.ok, one.diagnostics
    assert [row["score"] for row in one.value] == [9]


def test_ambiguous_take_selectors_leave_program_unchanged():
    source = """\
fn main()
    xs = [1, 2, 3, 4]
    return xs.take(3).take(1)

replace main.take = take(2)
"""
    loaded = load_source(source, filename="ambig-take.eve")
    assert any(d.code == "E17" for d in loaded.diagnostics)
    diagnostic = next(d for d in loaded.diagnostics if d.code == "E17")
    assert diagnostic.data["count"] == 2
    assert len(diagnostic.data["candidates"]) == 2
    takes = [
        expr.args[0].value.value
        for expr in iter_function_exprs(loaded.graph.functions["main"].decl)
        if isinstance(expr, ast.MethodCall) and expr.name == "take"
    ]
    assert takes == [1, 3] or takes == [3, 1]


def test_positional_and_named_argument_edits():
    source = """\
fn main()
    return combine(2, 3)

fn combine(a, b)
    return a * 10 + b
"""
    loaded = load_source(source, filename="args.eve")
    positional = loaded.apply_source("replace main.combine.args[1] = 8\n")
    assert run_source(consolidate(positional)).value == 28
    named = positional.apply_source("replace main.combine.args.a = 4\n")
    assert run_source(consolidate(named)).value == 48
    added = load_source(
        """\
fn main()
    return combine(2)

fn combine(a, b)
    return a * 10 + b
""",
        filename="add-named.eve",
    ).apply_source("replace main.combine.args.b = 7\n")
    assert "b: 7" in consolidate(added)
    assert run_source(consolidate(added)).value == 27
    missing = loaded.apply_source("replace main.combine.args[4] = 1\n")
    assert any(d.code == "E16" for d in missing.diagnostics)
    unknown = loaded.apply_source("replace main.combine.args.timeout = 1\n")
    assert any(d.code == "E16" for d in unknown.diagnostics)


def test_insert_before_and_nested_scope():
    source = """\
fn pick(flag)
    if flag
        value = 1
        return value
    value = 2
    return value

insert pick.before(value)
    seen = 1
"""
    loaded = load_source(source, filename="insert-before.eve")
    assert any(d.code == "E17" for d in loaded.diagnostics)

    unique = """\
fn pick()
    value = 2
    return value

insert pick.before(value)
    seen = 1
"""
    loaded = load_source(unique, filename="insert-before-ok.eve")
    assert not loaded.diagnostics, loaded.diagnostics
    text = consolidate(loaded)
    assert text.index("seen = 1") < text.index("value = 2")


def test_insert_invalid_scope_and_unreachable():
    missing = load_source(
        """\
fn main()
    return 1

insert main.after(absent)
    extra = 2
""",
        filename="missing-anchor.eve",
    )
    assert any(d.code == "E16" for d in missing.diagnostics)

    unknown_fn = load_source(
        """\
fn main()
    return 1

insert other.after(x)
    extra = 2
""",
        filename="missing-fn.eve",
    )
    assert any(d.code == "E18" for d in unknown_fn.diagnostics)

    unreachable = load_source(
        """\
fn main()
    return 1
    extra = 2

insert main.after(extra)
    later = 3
""",
        filename="unreachable.eve",
    )
    assert any(d.code == "E16" and "unreachable" in d.message for d in unreachable.diagnostics)


def test_old_snapshot_stays_unchanged_after_transaction():
    loaded = load_source(
        """\
fn main()
    return ranking([User(id: 1, name: "ada", score: 5, active: true)])

"""
        + RANKING,
        filename="snap.eve",
    )
    old = prepare(loaded, entry="main")
    assert old.ok, old.diagnostics
    updated = loaded.apply_source(
        """\
begin
    replace ranking.take = take(20)
    rename User.score -> points
commit
"""
    )
    new = prepare(updated, entry="main")
    assert new.ok, new.diagnostics
    first = execute(old.executable)
    second = execute(new.executable)
    again = execute(old.executable)
    assert first.ok and first.value[0]["score"] == 5
    assert second.ok and second.value[0]["points"] == 5
    assert again.ok and again.value[0]["score"] == 5


def test_unaffected_identities_survive_rename_and_insert():
    loaded = load_source(
        RANKING + "\nfn helper()\n    return 1\n",
        filename="ids.eve",
    )
    ranking_id = loaded.graph.functions["ranking"].symbol_id
    helper_id = loaded.graph.functions["helper"].symbol_id
    user_id = loaded.graph.record_ids["User"]
    active_id = loaded.graph.field_ids["User"]["active"]
    score_id = loaded.graph.field_ids["User"]["score"]
    updated = loaded.apply_source(
        """\
begin
    replace ranking.take.args[0] = 20
    rename User.score -> points
commit
"""
    )
    assert updated.graph.functions["ranking"].symbol_id == ranking_id
    assert updated.graph.functions["helper"].symbol_id == helper_id
    assert updated.graph.record_ids["User"] == user_id
    assert updated.graph.field_ids["User"]["active"] == active_id
    assert updated.graph.field_ids["User"]["points"] == score_id


def test_export_reload_and_repeated_export_are_identical():
    source = RANKING_TX
    first = export_source(source, filename="export.eve")
    with TemporaryDirectory() as tmp:
        other = Path(tmp) / "nested"
        other.mkdir()
        path = other / "program.eve"
        path.write_text(first, encoding="utf-8")
        reloaded = path.read_text(encoding="utf-8")
        second = export_source(reloaded, filename=str(path))
        third = export_program(load_source(second, filename=str(path)))
    assert first == second == third
    assert "begin" not in first
    assert "rename" not in first
    assert first.encode("utf-8") == second.encode("utf-8")


def test_export_rejects_unresolved_holes_and_pending_references():
    hole = load_source("fn main()\n    ?todo\n", filename="hole-export.eve")
    with pytest.raises(ConsolidateError):
        export_program(hole)
    pending = load_source("fn main()\n    return later()\n", filename="pending-export.eve")
    with pytest.raises(ConsolidateError):
        export_program(pending)


def test_revision_bound_node_selector_can_disambiguate():
    source = """\
fn main()
    xs = [1, 2, 3, 4]
    return xs.take(3).take(1)
"""
    loaded = load_source(source, filename="nodes.eve")
    takes = [
        expr
        for expr in iter_function_exprs(loaded.graph.functions["main"].decl)
        if isinstance(expr, ast.MethodCall) and expr.name == "take"
    ]
    inner = takes[-1]
    candidate = begin_transaction(loaded, base=loaded.revision)
    diagnostics = apply_candidate_node(
        candidate,
        inner.node_id,
        loaded.revision,
        ast.Call(
            span=inner.span,
            callee="take",
            args=[ast.Arg(span=inner.span, value=ast.IntLit(span=inner.span, value=2))],
        ),
    )
    assert diagnostics == []
    committed = commit_transaction(loaded, candidate)
    values = [
        expr.args[0].value.value
        for expr in iter_function_exprs(committed.graph.functions["main"].decl)
        if isinstance(expr, ast.MethodCall) and expr.name == "take"
    ]
    assert 2 in values
    stale = apply_node_replace(
        committed.graph,
        inner.node_id,
        loaded.revision,
        ast.IntLit(span=inner.span, value=9),
    )
    assert stale


def test_stale_base_does_not_publish_candidate():
    loaded = load_source("fn main()\n    return 1\n", filename="base.eve")
    candidate = begin_transaction(loaded, base=loaded.revision + 5)
    apply_candidate_text(candidate, "replace main.return = 2\n")
    committed = commit_transaction(loaded, candidate)
    assert committed.revision == loaded.revision
    assert run_source(consolidate(loaded)).value == 1


def test_rename_does_not_touch_strings_or_locals():
    source = """\
User(score:Int)

fn main()
    score = 4
    label = "score"
    user = User(score: 8)
    return score

rename User.score -> points
"""
    loaded = load_source(source, filename="literals.eve")
    assert not loaded.diagnostics, loaded.diagnostics
    text = consolidate(loaded)
    assert 'label = "score"' in text
    assert "score = 4" in text
    assert "User(score: 8)" not in text
    assert "User(points: 8)" in text
    assert run_source(text).value == 4


def test_transient_incompatibility_can_be_repaired_inside_transaction():
    source = """\
fn main()
    return 1

begin
    replace main.return = 1 + true
    replace main.return = 7
commit
"""
    loaded = load_source(source, filename="transient.eve")
    assert not loaded.diagnostics, loaded.diagnostics
    assert run_source(consolidate(loaded)).value == 7


@pytest.mark.parametrize("limit", [0, 1, 2, 5])
def test_generated_take_argument_edits(limit):
    source = f"""\
fn main()
    return [1, 2, 3, 4, 5].take({limit})
"""
    loaded = load_source(source, filename="gen-take.eve")
    updated = loaded.apply_source(f"replace main.take.args[0] = {limit}\n")
    result = run_source(consolidate(updated))
    assert result.ok, result.diagnostics
    assert result.value == [1, 2, 3, 4, 5][:limit]


def test_repeated_nested_method_replace_of_unique_filter():
    source = """\
Row(active:Bool, score:Int)

fn main()
    rows = [
        Row(active: true, score: 1),
        Row(active: false, score: 2),
        Row(active: true, score: 3)
    ]
    return rows.filter(.active).map(.score).take(2)

replace main.filter = filter(.score > 1)
"""
    loaded = load_source(source, filename="nested.eve")
    assert not loaded.diagnostics, loaded.diagnostics
    result = run_source(consolidate(loaded))
    assert result.ok, result.diagnostics
    assert result.value == [2, 3]


def test_check_still_reports_independent_errors_after_edit_engine():
    source = """\
fn main()
    return 42

fn unfinished()
    return 1 + true
"""
    ran = run_source(source, filename="iso-still.eve")
    checked = check_source(source, filename="iso-still.eve")
    assert ran.ok and ran.value == 42
    assert not checked.ok
