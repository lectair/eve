from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eve.core.consolidate import export_program
from eve.core.load import load_source
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.transaction import Candidate, begin_candidate, commit_candidate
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
    program = load_source(source, filename=filename)
    diagnostics = check_program(program)
    return CheckResult(ok=not diagnostics, diagnostics=diagnostics, revision=program.revision)


def run_source(
    source: str,
    filename: str = "<memory>",
    entry: str = "main",
    limits: Limits | None = None,
) -> RunResult:
    program = load_source(source, filename=filename)
    prepared = prepare(program, entry=entry)
    if not prepared.ok or prepared.executable is None:
        return RunResult(ok=False, diagnostics=prepared.diagnostics, revision=program.revision)
    executed = execute(prepared.executable, limits=limits)
    return RunResult(
        ok=executed.ok,
        value=executed.value,
        diagnostics=executed.diagnostics,
        revision=program.revision,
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


def load_file(path: str | Path) -> ResolvedProgram:
    file_path = Path(path)
    source = file_path.read_text(encoding="utf-8")
    return load_source(source, filename=str(file_path))


def export_source(source: str, filename: str = "<memory>") -> str:
    return export_program(load_source(source, filename=filename))


def begin_transaction(program: ResolvedProgram, base: int | None = None) -> Candidate:
    return begin_candidate(program, base=base)


def commit_transaction(program: ResolvedProgram, candidate: Candidate) -> ResolvedProgram:
    resolved, _diagnostics = commit_candidate(program, candidate)
    return resolved
