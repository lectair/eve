import json
import random
from itertools import product

from eve.api import load_source, run_source
from eve.core.consolidate import consolidate


def roundtrip(source: str):
    before = run_source(source)
    assert before.ok, before.diagnostics
    text = consolidate(load_source(source))
    after = run_source(text)
    assert after.ok, after.diagnostics
    assert after.value == before.value
    reloaded = consolidate(load_source(text))
    assert reloaded == text
    again = consolidate(load_source(reloaded))
    assert again == text
    return after.value, text


def test_billing_replace_survives_consolidation():
    source = """\
fn main()
    return [batches(0), batches(50), batches(51)]

fn batches(n)
    return n // 50

replace batches.return = (n + 49) // 50
"""
    value, text = roundtrip(source)
    assert value == [0, 1, 2]
    assert "(n + 49) // 50" in text


def test_grouping_matrix_preserves_arithmetic():
    failures = []
    for left_op, right_op in product(["+", "-", "*", "//", "%"], repeat=2):
        for pattern in ["(17 {0} 5) {1} 2", "17 {0} (5 {1} 2)"]:
            expr = pattern.format(left_op, right_op)
            try:
                roundtrip(f"fn main()\n    return {expr}\n")
            except AssertionError as error:
                failures.append((expr, str(error)))
    assert failures == []


def test_nested_arithmetic_unary_and_comparisons():
    expressions = [
        "-(2 + 3)",
        "-(-(4))",
        "2 * (3 + 1)",
        "(2 + 3) * 4",
        "10 - (3 - 1)",
        "20 // (2 * 2)",
        "17 - (5 + 2)",
        "(2 < 3) == (3 < 4)",
        "(2 < 3) != (4 < 3)",
        "1 + 2 * 3 - 4",
        "((1 + 2) * (3 + 4)) // 3",
        "min(1, 2 + 3) + max(4, 5)",
        '"a" + ("b" + "c")',
    ]
    for expr in expressions:
        roundtrip(f"fn main()\n    return {expr}\n")


def test_postfix_and_index_preserve_receivers():
    source = """\
fn main()
    xs = [10, 20, 30]
    return [xs.take(1 + 1).len, xs[1 + 1], (-xs[0]), [1, 2, 3].sum()]
"""
    value, _text = roundtrip(source)
    assert value == [2, 30, -10, 6]


def test_compact_function_keeps_grouping():
    source = """\
double(x) = (x + 1) * 2

fn main()
    return double(3)
"""
    value, text = roundtrip(source)
    assert value == 8
    assert "(x + 1) * 2" in text


def test_string_escaping_and_unicode_roundtrip():
    values = [
        "hello",
        'quote " here',
        "back\\slash",
        "a\nb",
        "a\tb",
        "line\r\n",
        "\x00",
        'á 🔥 " \\',
        "emoji 🔥 and accents áéí",
    ]
    for value in values:
        source = "fn main()\n    return " + json.dumps(value, ensure_ascii=False) + "\n"
        result, text = roundtrip(source)
        assert result == value
        encoded = json.dumps(value, ensure_ascii=False)
        assert encoded in text


def test_structural_edit_then_consolidation_and_reload():
    source = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    ?formula

resolve formula
    return a + b

replace calculate.return = (a * b) + 0
"""
    value, text = roundtrip(source)
    assert value == 24
    assert "resolve" not in text
    assert "replace" not in text
    assert "?formula" not in text


def test_control_flow_collections_and_records_roundtrip():
    source = """\
User(id:Int, name:Str, score:Int, active:Bool)

fn main()
    users = [
        User(id: 1, name: "ada", score: 5, active: true),
        User(id: 2, name: "bea", score: 9, active: true),
        User(id: 3, name: "cid", score: 12, active: false)
    ]
    return ranking(users)

fn ranking(users:User[])
    return users.filter(.active).sort(.score, desc).take(10)
"""
    value, _text = roundtrip(source)
    assert [row["name"] for row in value] == ["bea", "ada"]

    streak = """\
fn main()
    return longest([3, 4, 0, 3, 3, 3])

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
    value, _text = roundtrip(streak)
    assert value == 3


def _arith(rng: random.Random, depth: int) -> str:
    if depth <= 0 or rng.random() < 0.35:
        return str(rng.randint(1, 12))
    op = rng.choice(["+", "-", "*", "//", "%"])
    left = _arith(rng, depth - 1)
    right = _arith(rng, depth - 1)
    node = f"({left} {op} {right})"
    if rng.random() < 0.2:
        return f"(-{node})"
    return node


def _comparison(rng: random.Random, depth: int) -> str:
    left = _arith(rng, depth)
    right = _arith(rng, depth)
    op = rng.choice(["==", "!=", "<", "<=", ">", ">="])
    return f"({left} {op} {right})"


def test_generated_expression_roundtrips_are_stable():
    rng = random.Random(20261223)
    accepted = 0
    attempts = 0
    while accepted < 40 and attempts < 200:
        attempts += 1
        expr = _arith(rng, 3)
        source = f"fn main()\n    return {expr}\n"
        before = run_source(source)
        if not before.ok:
            continue
        value, text = roundtrip(source)
        assert isinstance(value, int)
        assert text == consolidate(load_source(text))
        if accepted % 2 == 0:
            predicate = _comparison(rng, 2)
            pred_source = f"fn main()\n    return {predicate}\n"
            pred = run_source(pred_source)
            if pred.ok:
                flag, _text = roundtrip(pred_source)
                assert flag in {True, False}
        accepted += 1
    assert accepted == 40


def test_generated_string_and_list_programs_roundtrip():
    rng = random.Random(20261223)
    alphabet = ["a", "Z", " ", '"', "\\", "\n", "\t", "á", "🔥", "\x00"]
    for _ in range(20):
        value = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 8)))
        source = "fn main()\n    return " + json.dumps(value, ensure_ascii=False) + "\n"
        result, _text = roundtrip(source)
        assert result == value

        numbers = [rng.randint(-9, 9) for _ in range(rng.randint(0, 6))]
        cap = rng.randint(0, 5)
        source = f"""\
fn main()
    return clamp({json.dumps(numbers)}, {cap})

fn clamp(xs:Int[], cap)
    result = []
    for x in xs
        result = result.append(min(cap, abs(x)))
    return result
"""
        result, _text = roundtrip(source)
        assert result == [min(cap, abs(n)) for n in numbers]
