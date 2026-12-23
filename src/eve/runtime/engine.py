from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from eve.ast import nodes as ast
from eve.ast.clone import clone_function
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic, Span
from eve.runtime.values import BoolValue, IntValue, StrValue, Value, to_json, type_name


@dataclass(frozen=True)
class Limits:
    max_steps: int = 1_000_000
    max_depth: int = 256


@dataclass
class Executable:
    program: ResolvedProgram
    entry: str
    functions: dict[str, ast.FunctionDef]
    snapshot_id: str = field(default_factory=lambda: uuid4().hex)
    revision: int | None = None


@dataclass
class PrepareResult:
    executable: Executable | None
    diagnostics: list[Diagnostic]

    @property
    def ok(self) -> bool:
        return self.executable is not None and not self.diagnostics


@dataclass
class ExecuteResult:
    ok: bool
    value: Any = None
    diagnostics: list[Diagnostic] = field(default_factory=list)
    state_id: str = ""


class RuntimeFailure(Exception):
    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


def prepare(program: ResolvedProgram, entry: str = "main") -> PrepareResult:
    # Parse, resolve, and edit errors always block preparation of a broken module.
    if program.diagnostics:
        return PrepareResult(None, program.diagnostics)

    if entry not in program.functions:
        return PrepareResult(
            None,
            [
                Diagnostic(
                    code="E10",
                    message=f"missing entry function {entry}",
                    target=entry,
                )
            ],
        )

    reachable = _reachable(program, entry)
    prep_diagnostics: list[Diagnostic] = []
    functions: dict[str, ast.FunctionDef] = {}
    for name in reachable:
        resolved = program.functions[name]
        if resolved.has_hole:
            hole = _first_hole(resolved.decl)
            prep_diagnostics.append(
                Diagnostic(
                    code="E11",
                    message=f"unresolved hole {hole.name if hole else ''}".strip(),
                    span=hole.span if hole else resolved.decl.span,
                    target=f"{name}.{hole.name}" if hole else name,
                )
            )
        if resolved.unsupported:
            prep_diagnostics.append(
                Diagnostic(
                    code="U01",
                    message=f"{name} uses constructs not executable in this milestone: {', '.join(sorted(set(resolved.unsupported)))}",
                    span=resolved.decl.span,
                    target=name,
                )
            )
        functions[name] = clone_function(resolved.decl)

    if prep_diagnostics:
        return PrepareResult(None, prep_diagnostics)
    return PrepareResult(
        Executable(
            program=program,
            entry=entry,
            functions=functions,
            revision=program.revision,
        ),
        [],
    )


def execute(
    executable: Executable,
    input: Any = None,  # noqa: A002
    limits: Limits | None = None,
) -> ExecuteResult:
    limits = limits or Limits()
    state = _State(executable=executable, limits=limits, state_id=uuid4().hex)
    try:
        if input is not None:
            raise RuntimeFailure(
                Diagnostic(code="E13", message="typed host input is not part of milestone 2")
            )
        entry = executable.functions[executable.entry]
        if entry.params:
            raise RuntimeFailure(
                Diagnostic(
                    code="E13",
                    message="main with input requires milestone 6 typed JSON input",
                    span=entry.span,
                    target=entry.name,
                )
            )
        value = state.call(executable.entry, [], entry.span)
        return ExecuteResult(ok=True, value=to_json(value), state_id=state.state_id)
    except RuntimeFailure as failure:
        return ExecuteResult(ok=False, diagnostics=[failure.diagnostic], state_id=state.state_id)


def check_program(program: ResolvedProgram) -> list[Diagnostic]:
    diagnostics = list(program.diagnostics)
    for resolved in program.functions.values():
        if resolved.has_hole:
            hole = _first_hole(resolved.decl)
            diagnostics.append(
                Diagnostic(
                    code="E11",
                    message=f"unresolved hole {hole.name if hole else ''}".strip(),
                    span=hole.span if hole else resolved.decl.span,
                    target=f"{resolved.name}.{hole.name}" if hole else resolved.name,
                )
            )
        if resolved.unsupported:
            diagnostics.append(
                Diagnostic(
                    code="U01",
                    message=(
                        f"{resolved.name} uses constructs not executable in this milestone: "
                        f"{', '.join(sorted(set(resolved.unsupported)))}"
                    ),
                    span=resolved.decl.span,
                    target=resolved.name,
                )
            )
    return diagnostics


def _reachable(program: ResolvedProgram, entry: str) -> list[str]:
    seen: list[str] = []
    stack = [entry]
    while stack:
        name = stack.pop()
        if name in seen or name not in program.functions:
            continue
        seen.append(name)
        stack.extend(reversed(program.functions[name].calls))
    return seen


def _first_hole(decl: ast.FunctionDef) -> ast.Hole | None:
    for stmt in decl.body.statements:
        found = _hole_in_stmt(stmt)
        if found is not None:
            return found
    return None


def _hole_in_stmt(stmt: ast.Stmt) -> ast.Hole | None:
    if isinstance(stmt, ast.Hole):
        return stmt
    if isinstance(stmt, ast.If):
        for inner in stmt.then_block.statements:
            found = _hole_in_stmt(inner)
            if found:
                return found
        if stmt.else_block:
            for inner in stmt.else_block.statements:
                found = _hole_in_stmt(inner)
                if found:
                    return found
    if isinstance(stmt, ast.While):
        for inner in stmt.body.statements:
            found = _hole_in_stmt(inner)
            if found:
                return found
    return None


class _State:
    def __init__(self, executable: Executable, limits: Limits, state_id: str) -> None:
        self.executable = executable
        self.limits = limits
        self.state_id = state_id
        self.steps = 0
        self.depth = 0

    def step(self, span: Span | None = None) -> None:
        self.steps += 1
        if self.steps > self.limits.max_steps:
            raise RuntimeFailure(
                Diagnostic(code="E21", message="execution step limit exceeded", span=span)
            )

    def call(self, name: str, args: list[Value], span: Span) -> Value:
        self.step(span)
        if self.depth >= self.limits.max_depth:
            raise RuntimeFailure(
                Diagnostic(
                    code="E22",
                    message="execution depth limit exceeded",
                    span=span,
                    target=name,
                )
            )
        function = self.executable.functions[name]
        if len(args) != len(function.params):
            raise RuntimeFailure(
                Diagnostic(
                    code="E05",
                    message=f"{name} expects {len(function.params)} arguments, got {len(args)}",
                    span=span,
                    target=name,
                )
            )
        frame: dict[str, Value] = {}
        for param, value in zip(function.params, args, strict=True):
            frame[param.name] = value
        self.depth += 1
        try:
            result = self._exec_block(function, frame)
        finally:
            self.depth -= 1
        if result is None:
            raise RuntimeFailure(
                Diagnostic(
                    code="E23",
                    message=f"{name} finished without returning a value",
                    span=function.span,
                    target=name,
                )
            )
        return result

    def _exec_block(self, function: ast.FunctionDef, frame: dict[str, Value]) -> Value | None:
        for stmt in function.body.statements:
            self.step(stmt.span)
            if isinstance(stmt, ast.Assign):
                frame[stmt.name] = self._eval(stmt.value, function, frame)
                continue
            if isinstance(stmt, ast.Return):
                return self._eval(stmt.value, function, frame)
            if isinstance(stmt, ast.Hole):
                raise RuntimeFailure(
                    Diagnostic(
                        code="E11",
                        message=f"unresolved hole {stmt.name}",
                        span=stmt.span,
                        target=f"{function.name}.{stmt.name}",
                    )
                )
            raise RuntimeFailure(
                Diagnostic(
                    code="U01",
                    message=f"statement {stmt.kind} is not executable in this milestone",
                    span=stmt.span,
                    target=function.name,
                )
            )
        return None

    def _eval(self, expr: ast.Expr, function: ast.FunctionDef, frame: dict[str, Value]) -> Value:
        self.step(expr.span)
        if isinstance(expr, ast.IntLit):
            return IntValue(expr.value)
        if isinstance(expr, ast.BoolLit):
            return BoolValue(expr.value)
        if isinstance(expr, ast.StrLit):
            return StrValue(expr.value)
        if isinstance(expr, ast.Name):
            if expr.name not in frame:
                raise RuntimeFailure(
                    Diagnostic(
                        code="E03",
                        message=f"undefined name {expr.name}",
                        span=expr.span,
                        target=expr.name,
                    )
                )
            return frame[expr.name]
        if isinstance(expr, ast.Unary):
            operand = self._eval(expr.operand, function, frame)
            if not isinstance(operand, IntValue):
                raise RuntimeFailure(
                    Diagnostic(
                        code="E12",
                        message="unary minus requires Int",
                        span=expr.span,
                        expected="Int",
                        received=type_name(operand),
                    )
                )
            return IntValue(-operand.value)
        if isinstance(expr, ast.Binary):
            left = self._eval(expr.left, function, frame)
            right = self._eval(expr.right, function, frame)
            return _binary(expr.op, left, right, expr.span)
        if isinstance(expr, ast.Call):
            args = [self._eval(arg.value, function, frame) for arg in expr.args]
            callee = expr.resolved or expr.callee
            if callee not in self.executable.functions:
                raise RuntimeFailure(
                    Diagnostic(
                        code="E03",
                        message=f"undefined function {expr.callee}",
                        span=expr.span,
                        target=expr.callee,
                    )
                )
            return self.call(callee, args, expr.span)
        raise RuntimeFailure(
            Diagnostic(
                code="U01",
                message=f"expression {expr.kind} is not executable in this milestone",
                span=expr.span,
                target=function.name,
            )
        )


def _binary(op: str, left: Value, right: Value, span: Span) -> Value:
    if op in {"+", "-", "*", "//", "%"}:
        if op == "+" and isinstance(left, StrValue) and isinstance(right, StrValue):
            return StrValue(left.value + right.value)
        if not isinstance(left, IntValue) or not isinstance(right, IntValue):
            raise RuntimeFailure(
                Diagnostic(
                    code="E12",
                    message=f"operator {op} requires Int operands",
                    span=span,
                    expected="Int",
                    received=f"{type_name(left)},{type_name(right)}",
                )
            )
        if op in {"//", "%"} and right.value == 0:
            raise RuntimeFailure(
                Diagnostic(code="E20", message="division by zero", span=span)
            )
        if op == "+":
            return IntValue(left.value + right.value)
        if op == "-":
            return IntValue(left.value - right.value)
        if op == "*":
            return IntValue(left.value * right.value)
        if op == "//":
            return IntValue(left.value // right.value)
        return IntValue(left.value % right.value)

    if type_name(left) != type_name(right):
        raise RuntimeFailure(
            Diagnostic(
                code="E12",
                message=f"cannot compare {type_name(left)} with {type_name(right)}",
                span=span,
                expected=type_name(left),
                received=type_name(right),
            )
        )
    if op == "==":
        return BoolValue(left.value == right.value)
    if op == "!=":
        return BoolValue(left.value != right.value)
    if not isinstance(left, (IntValue, StrValue)):
        raise RuntimeFailure(
            Diagnostic(
                code="E12",
                message=f"operator {op} is not defined for {type_name(left)}",
                span=span,
            )
        )
    if op == "<":
        return BoolValue(left.value < right.value)
    if op == "<=":
        return BoolValue(left.value <= right.value)
    if op == ">":
        return BoolValue(left.value > right.value)
    if op == ">=":
        return BoolValue(left.value >= right.value)
    raise RuntimeFailure(Diagnostic(code="E12", message=f"unknown operator {op}", span=span))
