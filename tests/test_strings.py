import json

from eve.api import check_source, load_source, run_source
from eve.core.consolidate import ConsolidateError, consolidate
from eve.parser.parser import parse_source
from eve.parser.strings import has_unpaired_surrogate


def test_unpaired_high_surrogate_is_rejected():
    source = 'fn main()\n    return "\\ud800"\n'
    module = parse_source(source, filename="surrogate.eve")
    assert any(d.code == "E01" and "surrogate" in d.message for d in module.diagnostics)
    loaded = load_source(source, filename="surrogate.eve")
    assert any(d.code == "E01" for d in loaded.diagnostics)
    checked = check_source(source, filename="surrogate.eve")
    ran = run_source(source, filename="surrogate.eve")
    assert not checked.ok
    assert not ran.ok


def test_unpaired_low_surrogate_is_rejected():
    source = 'fn main()\n    return "\\udc00"\n'
    result = check_source(source, filename="low-surrogate.eve")
    assert not result.ok
    assert any("surrogate" in d.message for d in result.diagnostics)


def test_valid_surrogate_pair_and_unicode_are_preserved():
    values = [
        "\U0001f600",
        "emoji 🔥 and accents áéí",
        "plain",
        "quote \" here",
        "a\nb",
    ]
    for value in values:
        source = "fn main()\n    return " + json.dumps(value, ensure_ascii=True) + "\n"
        result = run_source(source, filename="unicode.eve")
        assert result.ok, result.diagnostics
        assert result.value == value
        text = consolidate(load_source(source))
        text.encode("utf-8")
        again = run_source(text, filename="unicode-reload.eve")
        assert again.ok and again.value == value


def test_independent_function_with_surrogate_does_not_erase_main():
    source = 'fn main()\n    return 1\n\nfn bad()\n    return "\\ud800"\n'
    module = parse_source(source, filename="mixed-surrogate.eve")
    assert any(getattr(item, "name", None) == "main" for item in module.items)
    checked = check_source(source, filename="mixed-surrogate.eve")
    assert not checked.ok


def test_consolidate_refuses_unpaired_surrogate_value():
    source = 'fn main()\n    return "ok"\n'
    program = load_source(source)
    program.functions["main"].decl.body.statements[0].value.value = "\ud800"
    try:
        consolidate(program)
    except (ConsolidateError, UnicodeEncodeError):
        return
    raise AssertionError("unpaired surrogate reached exportable source")


def test_json_pair_is_not_an_unpaired_surrogate():
    decoded = json.loads('"\\ud83d\\ude00"')
    assert decoded == "😀"
    assert not has_unpaired_surrogate(decoded)
