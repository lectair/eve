from eve.parser.parser import parse_source


FORWARD = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    ?formula

resolve formula
    return a + b

replace calculate.return = a * b
"""


CONSOLIDATED = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    return a * b
"""


def test_parse_consolidated_program_keeps_spans():
    module = parse_source(CONSOLIDATED, filename="calculate.eve")
    assert module.diagnostics == []
    assert [item.name for item in module.functions] == ["main", "calculate"]
    main = module.functions[0]
    assert main.span.start_line == 1
    assert main.body.statements[0].span.start_line == 2
    call = main.body.statements[0].value
    assert call.callee == "calculate"
    assert [arg.value.value for arg in call.args] == [6, 4]


def test_parse_forward_example_including_hole_resolve_and_replace():
    module = parse_source(FORWARD, filename="forward.eve")
    assert module.diagnostics == []
    kinds = [item.kind for item in module.items]
    assert kinds == ["function", "function", "resolve", "replace"]
    calculate = module.functions[1]
    hole = calculate.body.statements[0]
    assert hole.kind == "hole"
    assert hole.name == "formula"
    resolve = module.items[2]
    assert resolve.name == "formula"
    replace = module.items[3]
    assert replace.target.function == "calculate"
    assert replace.target.selector == "return"


def test_parse_rejects_tabs_in_indentation():
    source = "fn main()\n\treturn 1\n"
    module = parse_source(source, filename="tabs.eve")
    assert module.diagnostics
    assert module.diagnostics[0].code == "E01"


def test_incomplete_fragment_is_not_a_confirmed_syntax_error():
    module = parse_source("fn main()\n    return ", filename="partial.eve", complete=False)
    assert module.incomplete is True
    assert all(d.code != "E01" or d.incomplete for d in module.diagnostics)


def test_parse_assignment_records_and_typed_params():
    source = """\
fn ranking(users:User[])
    valid = users
    return valid

User(id:Int, name:Str, score:Int, active:Bool)
"""
    module = parse_source(source, filename="ranking.eve")
    assert module.diagnostics == []
    ranking = module.functions[0]
    assert ranking.params[0].type_expr is not None
    assert ranking.params[0].type_expr.name == "User"
    assert ranking.params[0].type_expr.list_depth == 1
    assign = ranking.body.statements[0]
    assert assign.kind == "assign"
    assert assign.value.kind == "name"
    record = module.records[0]
    assert [field.name for field in record.fields] == ["id", "name", "score", "active"]
    assert record.fields[0].type_expr.name == "Int"


def test_parse_for_loop_keeps_binding_and_body():
    source = """\
fn total(values:Int[])
    result = 0
    for value in values
        result = result + value
    return result
"""
    module = parse_source(source, filename="for.eve")
    assert module.diagnostics == []
    body = module.functions[0].body.statements
    assert [stmt.kind for stmt in body] == ["assign", "for", "return"]
    assert body[1].name == "value"


def test_parse_fibonacci_control_flow_and_collections():
    source = """\
fn main()
    return fibonacci(10)

fn fibonacci(n)
    if n <= 0
        return []
    seq = [0, 1]
    while seq.len < n
        seq = seq.append(seq[-1] + seq[-2])
    return seq.take(n)
"""
    module = parse_source(source, filename="fibonacci.eve")
    assert module.diagnostics == []
    fib = module.functions[1]
    assert [stmt.kind for stmt in fib.body.statements] == ["if", "assign", "while", "return"]


def test_recovery_keeps_later_valid_function():
    source = """\
fn broken(
    return 1

fn main()
    return 2
"""
    module = parse_source(source, filename="broken.eve")
    assert module.diagnostics
    names = [fn.name for fn in module.functions]
    assert "main" in names


def test_utf8_bom_is_accepted():
    module = parse_source("\ufefffn main()\n    return 1\n", filename="bom.eve")
    assert module.diagnostics == []
    assert module.functions[0].name == "main"


def test_crlf_and_comments_do_not_change_parse():
    source = "# header\r\nfn main()\r\n    return 3  # trailing\r\n"
    module = parse_source(source, filename="crlf.eve")
    assert module.diagnostics == []
    assert module.functions[0].body.statements[0].value.value == 3
