from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eve.core.resolve import resolve_module
from eve.diagnostics.diagnostic import Diagnostic
from eve.parser.parser import parse_source
from eve.runtime.engine import Limits, check_program, execute, prepare


@dataclass
class CheckResult:
    ok: bool
    diagnostics: list[Diagnostic] = field(default_factory=list)
    revision: int | None = None


@dataclass
class RunResult:
    ok: bool
    value: Any = None
    diagnostics: list[Diagnostic] = field(default_factory=list)
    revision: int | None = None
    state_id: str = ""


def check_source(source: str, filename: str = "<memory>") -> CheckResult:
    module = parse_source(source, filename=filename, complete=True)
    program = resolve_module(module)
    diagnostics = check_program(program)
    return CheckResult(ok=not diagnostics, diagnostics=diagnostics)


def run_source(
    source: str,
    filename: str = "<memory>",
    entry: str = "main",
    limits: Limits | None = None,
) -> RunResult:
    module = parse_source(source, filename=filename, complete=True)
    program = resolve_module(module)
    prepared = prepare(program, entry=entry)
    if not prepared.ok or prepared.executable is None:
        return RunResult(ok=False, diagnostics=prepared.diagnostics)
    executed = execute(prepared.executable, limits=limits)
    return RunResult(
        ok=executed.ok,
        value=executed.value,
        diagnostics=executed.diagnostics,
        state_id=executed.state_id,
    )


def check_file(path: str | Path) -> CheckResult:
    file_path = Path(path)
    source = file_path.read_text(encoding="utf-8")
    return check_source(source, filename=str(file_path))


def run_file(path: str | Path, limits: Limits | None = None) -> RunResult:
    file_path = Path(path)
    source = file_path.read_text(encoding="utf-8")
    return run_source(source, filename=str(file_path), limits=limits)
