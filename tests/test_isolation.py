from eve.api import check_source, run_source


def test_independent_type_error_does_not_block_main():
    source = """\
fn main()
    return 42

fn unfinished()
    return 1 + true
"""
    ran = run_source(source, filename="iso-run.eve")
    checked = check_source(source, filename="iso-check.eve")
    assert ran.ok, ran.diagnostics
    assert ran.value == 42
    assert not checked.ok
    assert any(d.code == "E12" for d in checked.diagnostics)


def test_reachable_type_error_blocks_run():
    source = """\
fn main()
    return unfinished()

fn unfinished()
    return 1 + true
"""
    ran = run_source(source, filename="iso-reach.eve")
    assert not ran.ok
    assert any(d.code == "E12" for d in ran.diagnostics)


def test_independent_caller_does_not_contaminate_monomorphic_entry():
    source = """\
fn main()
    return twice(3)

fn twice(n)
    return n + n

fn other()
    return twice("x")
"""
    ran = run_source(source, filename="iso-mono-run.eve")
    checked = check_source(source, filename="iso-mono-check.eve")
    assert ran.ok, ran.diagnostics
    assert ran.value == 6
    assert not checked.ok
    assert any(d.code == "E12" for d in checked.diagnostics)


def test_invalid_edit_still_blocks_run():
    source = """\
fn main()
    return 4

resolve missing
    return 1
"""
    ran = run_source(source, filename="iso-edit.eve")
    assert not ran.ok
    assert any(d.code == "E15" for d in ran.diagnostics)


def test_independent_hole_still_allows_main():
    source = """\
fn main()
    return 7

fn pending()
    ?later
"""
    ran = run_source(source, filename="iso-hole.eve")
    checked = check_source(source, filename="iso-hole-check.eve")
    assert ran.ok and ran.value == 7
    assert not checked.ok
    assert any(d.code == "E11" for d in checked.diagnostics)
