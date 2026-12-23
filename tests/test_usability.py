import random

from eve.api import load_source, run_source
from eve.runtime.engine import execute, prepare


JOURNEY = "Journey(id:Int, steps:Int, abandoned:Bool)"


def journey_source(rows: list[tuple[int, int, bool]], limit: int) -> str:
    items = ", ".join(
        f"Journey(id: {row_id}, steps: {steps}, abandoned: {'true' if abandoned else 'false'})"
        for row_id, steps, abandoned in rows
    )
    return f"""\
fn main()
    return select([{items}])

fn select(rows:Journey[])
    return rows.filter(.abandoned).sort(.steps, desc).take({limit}).map(.id)

{JOURNEY}
"""


def reference_select(rows: list[tuple[int, int, bool]], limit: int) -> list[int]:
    abandoned = [row for row in rows if row[2]]
    ordered = sorted(enumerate(abandoned), key=lambda item: (-item[1][1], item[0]))
    return [row[1][0] for row in ordered[:limit]]


def discount(cents: int) -> int:
    if cents >= 10000:
        return cents - (cents * 15 // 100)
    return cents


def longest_streak(events: list[int]) -> int:
    current = 0
    best = 0
    for event in events:
        if event >= 3:
            current += 1
            best = max(best, current)
        else:
            current = 0
    return best


def batches(n: int) -> int:
    return (n + 49) // 50


def test_workload_a_events_and_structural_limit_change():
    rows = [(1, 2, False), (2, 5, True), (3, 5, True), (4, 9, True), (5, 1, True)]
    source = journey_source(rows, 2)
    first = run_source(source, filename="events.eve")
    assert first.ok, first.diagnostics
    assert first.value == reference_select(rows, 2)
    loaded = load_source(source, filename="events.eve")
    updated = loaded.apply_source("replace select.take = take(3)\n")
    prepared = prepare(updated, entry="main")
    assert prepared.ok, prepared.diagnostics
    assert execute(prepared.executable).value == reference_select(rows, 3)
    old = prepare(loaded, entry="main")
    assert execute(old.executable).value == reference_select(rows, 2)


def test_workload_b_discount_boundaries():
    source = """\
fn main()
    return [price(9999), price(10000), price(10001), price(20000)]

fn price(cents)
    if cents >= 10000
        return cents - cents * 15 // 100
    return cents
"""
    result = run_source(source, filename="discount.eve")
    assert result.ok, result.diagnostics
    assert result.value == [discount(9999), discount(10000), discount(10001), discount(20000)]


def test_workload_c_longest_streak_examples():
    cases = {
        "[]": 0,
        "[3]": 1,
        "[3,4,0,3,3,3]": 3,
        "[2,2]": 0,
        "[5,4,0,3]": 2,
    }
    for literal, expected in cases.items():
        source = f"""\
fn main()
    return longest({literal})

fn longest(events:Int[])
    current = 0
    best = 0
    for event in events
        if event >= 3
            current = current + 1
            best = max(best, current)
        else
            current = 0
    return best
"""
        result = run_source(source, filename="streak.eve")
        assert result.ok, result.diagnostics
        assert result.value == expected


def test_workload_d_hole_inside_conditional():
    source = """\
fn main()
    return retry(true)

fn retry(failed)
    if failed
        ?again
    return 0

resolve again
    return 1
"""
    result = run_source(source, filename="retry.eve")
    assert result.ok, result.diagnostics
    assert result.value == 1


def test_workload_e_billing_replace_and_snapshot():
    source = """\
fn main()
    return batches(50)

fn batches(n)
    return n // 50
"""
    loaded = load_source(source, filename="bill.eve")
    old = prepare(loaded, entry="main")
    assert old.ok, old.diagnostics
    updated = loaded.apply_source("replace batches.return = (n + 49) // 50\n")
    new = prepare(updated, entry="main")
    assert new.ok, new.diagnostics
    assert execute(old.executable).value == 1
    assert execute(new.executable).value == batches(50)
    changed = load_source(source.replace("return batches(50)", "return batches(51)"), filename="bill-51.eve")
    before = prepare(changed, entry="main")
    after = prepare(changed.apply_source("replace batches.return = (n + 49) // 50\n"), entry="main")
    assert execute(before.executable).value == 1
    assert execute(after.executable).value == 2
    assert execute(before.executable).value == 1


def test_generated_event_cases():
    rng = random.Random(42)
    for index in range(100):
        size = rng.randint(0, 12)
        rows = [(i + 1, rng.randint(0, 20), rng.choice([True, False])) for i in range(size)]
        limit = rng.randint(0, 5)
        result = run_source(journey_source(rows, limit), filename=f"events-{index}.eve")
        assert result.ok, result.diagnostics
        assert result.value == reference_select(rows, limit)


def test_generated_discount_cases():
    rng = random.Random(42)
    for index in range(100):
        cents = rng.randint(0, 50000)
        source = f"""\
fn main()
    return price({cents})

fn price(cents)
    if cents >= 10000
        return cents - cents * 15 // 100
    return cents
"""
        result = run_source(source, filename=f"discount-{index}.eve")
        assert result.ok, result.diagnostics
        assert result.value == discount(cents)


def test_generated_streak_cases():
    rng = random.Random(42)
    for index in range(100):
        events = [rng.randint(0, 6) for _ in range(rng.randint(0, 16))]
        literal = "[" + ", ".join(str(value) for value in events) + "]"
        source = f"""\
fn main()
    return longest({literal})

fn longest(events:Int[])
    current = 0
    best = 0
    for event in events
        if event >= 3
            current = current + 1
            best = max(best, current)
        else
            current = 0
    return best
"""
        result = run_source(source, filename=f"streak-{index}.eve")
        assert result.ok, result.diagnostics
        assert result.value == longest_streak(events)


def test_generated_retry_cases():
    rng = random.Random(42)
    for index in range(100):
        failed = rng.choice([True, False])
        source = f"""\
fn main()
    return retry({'true' if failed else 'false'})

fn retry(flag)
    if flag
        ?again
    return 0

resolve again
    return 1
"""
        result = run_source(source, filename=f"retry-{index}.eve")
        assert result.ok, result.diagnostics
        assert result.value == (1 if failed else 0)


def test_generated_billing_cases():
    rng = random.Random(42)
    for index in range(100):
        n = rng.randint(0, 400)
        source = f"""\
fn main()
    return batches({n})

fn batches(n)
    return n // 50
"""
        loaded = load_source(source, filename=f"bill-{index}.eve")
        updated = loaded.apply_source("replace batches.return = (n + 49) // 50\n")
        prepared = prepare(updated, entry="main")
        assert prepared.ok, prepared.diagnostics
        assert execute(prepared.executable).value == batches(n)


def test_type_changing_edit_keeps_previous_snapshot():
    source = """\
fn main()
    return total([1, 2, 3])

fn total(values:Int[])
    result = 0
    for value in values
        result = result + value
    return result
"""
    loaded = load_source(source, filename="snap-for.eve")
    old = prepare(loaded, entry="main")
    updated = loaded.apply_source("replace total.return = result + true\n")
    assert any(d.code == "E12" for d in updated.diagnostics)
    assert execute(old.executable).value == 6
