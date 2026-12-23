from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import uuid4

from eve.ast import nodes as ast
from eve.ast.clone import clone_function
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic, Span
from eve.runtime.builtins import AGGREGATES, BUILTINS
from eve.types.infer import infer_closure
from eve.runtime.values import (
    BoolValue,
    IntValue,
    ListValue,
    RecordValue,
    StrValue,
    Value,
    to_json,
    type_name,
)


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
    if program.failed_publication:
        diagnostics = list(program.diagnostics or program.resolve_diagnostics)
        return PrepareResult(None, diagnostics)

    resolve_diagnostics = list(program.resolve_diagnostics or program.diagnostics)
    integrity = [diagnostic for diagnostic in resolve_diagnostics if diagnostic.owner is None]
    if integrity:
        return PrepareResult(None, integrity)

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
    reachable_set = set(reachable)
    prep_diagnostics = [
        diagnostic
        for diagnostic in resolve_diagnostics
        if diagnostic.owner in reachable_set
    ]
    prep_diagnostics.extend(infer_closure(program, reachable_set))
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
        return PrepareResult(None, _dedupe_diagnostics(prep_diagnostics))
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
    if isinstance(stmt, ast.For):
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
        return self._exec_statements(function, frame, function.body.statements)

    def _exec_statements(
        self,
        function: ast.FunctionDef,
        frame: dict[str, Value],
        statements: list[ast.Stmt],
    ) -> Value | None:
        for stmt in statements:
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
            if isinstance(stmt, ast.If):
                condition = self._eval(stmt.condition, function, frame)
                if not isinstance(condition, BoolValue):
                    raise RuntimeFailure(
                        Diagnostic(
                            code="E12",
                            message="if condition must be Bool",
                            span=stmt.condition.span,
                            expected="Bool",
                            received=type_name(condition),
                        )
                    )
                branch = stmt.then_block if condition.value else stmt.else_block
                if branch is None:
                    continue
                result = self._exec_statements(function, frame, branch.statements)
                if result is not None:
                    return result
                continue
            if isinstance(stmt, ast.While):
                while True:
                    self.step(stmt.span)
                    condition = self._eval(stmt.condition, function, frame)
                    if not isinstance(condition, BoolValue):
                        raise RuntimeFailure(
                            Diagnostic(
                                code="E12",
                                message="while condition must be Bool",
                                span=stmt.condition.span,
                                expected="Bool",
                                received=type_name(condition),
                            )
                        )
                    if not condition.value:
                        break
                    result = self._exec_statements(function, frame, stmt.body.statements)
                    if result is not None:
                        return result
                continue
            if isinstance(stmt, ast.For):
                iterable = self._eval(stmt.iterable, function, frame)
                if not isinstance(iterable, ListValue):
                    raise RuntimeFailure(
                        Diagnostic(
                            code="E12",
                            message="for requires a list",
                            span=stmt.iterable.span,
                            expected="List",
                            received=type_name(iterable),
                        )
                    )
                previous = frame.get(stmt.name)
                had_previous = stmt.name in frame
                try:
                    for item in iterable.items:
                        self.step(stmt.span)
                        frame[stmt.name] = item
                        result = self._exec_statements(function, frame, stmt.body.statements)
                        if result is not None:
                            return result
                finally:
                    if had_previous:
                        frame[stmt.name] = previous
                    else:
                        frame.pop(stmt.name, None)
                continue
            raise RuntimeFailure(
                Diagnostic(
                    code="U01",
                    message=f"statement {stmt.kind} is not executable in this milestone",
                    span=stmt.span,
                    target=function.name,
                )
            )
        return None

    def _eval(
        self,
        expr: ast.Expr,
        function: ast.FunctionDef,
        frame: dict[str, Value],
        implicit: Value | None = None,
    ) -> Value:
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
        if isinstance(expr, ast.ImplicitField):
            if implicit is None:
                raise RuntimeFailure(
                    Diagnostic(
                        code="E27",
                        message=f"implicit field .{expr.name} requires filter, map, or sort",
                        span=expr.span,
                    )
                )
            return _read_field(implicit, expr.name, expr.span)
        if isinstance(expr, ast.Unary):
            operand = self._eval(expr.operand, function, frame, implicit)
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
            left = self._eval(expr.left, function, frame, implicit)
            right = self._eval(expr.right, function, frame, implicit)
            return _binary(expr.op, left, right, expr.span)
        if isinstance(expr, ast.ListLit):
            return ListValue(tuple(self._eval(item, function, frame, implicit) for item in expr.elements))
        if isinstance(expr, ast.Index):
            receiver = self._eval(expr.receiver, function, frame, implicit)
            index = self._eval(expr.index, function, frame, implicit)
            return _index(receiver, index, expr.span)
        if isinstance(expr, ast.Call):
            return self._eval_call(expr, function, frame, implicit)
        if isinstance(expr, ast.MethodCall):
            return self._eval_method(expr, function, frame, implicit)
        raise RuntimeFailure(
            Diagnostic(
                code="U01",
                message=f"expression {expr.kind} is not executable in this milestone",
                span=expr.span,
                target=function.name,
            )
        )

    def _eval_call(
        self,
        expr: ast.Call,
        function: ast.FunctionDef,
        frame: dict[str, Value],
        implicit: Value | None,
    ) -> Value:
        evaluated = [(arg, self._eval(arg.value, function, frame, implicit)) for arg in expr.args]
        if expr.callee_kind == "builtin" or (expr.callee in BUILTINS and expr.callee not in self.executable.functions):
            return _eval_builtin(expr.callee, [value for _arg, value in evaluated], expr.span)
        if expr.callee_kind == "record":
            record = self.executable.program.records.get(expr.callee)
            if record is None:
                raise RuntimeFailure(
                    Diagnostic(code="E03", message=f"undefined record {expr.callee}", span=expr.span, target=expr.callee)
                )
            names = [field.name for field in record.fields]
            bound = _bind_evaluated(expr.callee, names, evaluated, expr.span)
            return RecordValue(expr.callee, tuple((name, bound[name]) for name in names))
        callee = expr.resolved or expr.callee
        if callee not in self.executable.functions:
            raise RuntimeFailure(
                Diagnostic(code="E03", message=f"undefined function {expr.callee}", span=expr.span, target=expr.callee)
            )
        names = [param.name for param in self.executable.functions[callee].params]
        bound = _bind_evaluated(callee, names, evaluated, expr.span)
        return self.call(callee, [bound[name] for name in names], expr.span)

    def _eval_method(
        self,
        expr: ast.MethodCall,
        function: ast.FunctionDef,
        frame: dict[str, Value],
        implicit: Value | None,
    ) -> Value:
        receiver = self._eval(expr.receiver, function, frame, implicit)
        if expr.args is None:
            if isinstance(receiver, ListValue) and expr.name == "len":
                return IntValue(len(receiver.items))
            return _read_field(receiver, expr.name, expr.span)
        if not isinstance(receiver, ListValue):
            raise RuntimeFailure(
                Diagnostic(
                    code="E12",
                    message=f"{expr.name} requires a list receiver",
                    span=expr.span,
                    received=type_name(receiver),
                )
            )
        if expr.name == "append":
            value = self._eval(expr.args[0].value, function, frame, implicit)
            return ListValue(receiver.items + (value,))
        if expr.name == "take":
            count = self._eval(expr.args[0].value, function, frame, implicit)
            if not isinstance(count, IntValue):
                raise RuntimeFailure(Diagnostic(code="E12", message="take requires Int", span=expr.span))
            limit = max(0, min(count.value, len(receiver.items)))
            return ListValue(receiver.items[:limit])
        if expr.name == "filter":
            kept = []
            for item in receiver.items:
                pred = self._eval(expr.args[0].value, function, frame, item)
                if not isinstance(pred, BoolValue):
                    raise RuntimeFailure(Diagnostic(code="E12", message="filter requires Bool", span=expr.span))
                if pred.value:
                    kept.append(item)
            return ListValue(tuple(kept))
        if expr.name == "map":
            mapped = tuple(self._eval(expr.args[0].value, function, frame, item) for item in receiver.items)
            return ListValue(mapped)
        if expr.name == "sort":
            reverse = False
            if len(expr.args) == 2:
                direction = expr.args[1].value
                reverse = isinstance(direction, ast.Name) and direction.name == "desc"
            decorated = []
            for index, item in enumerate(receiver.items):
                key = self._eval(expr.args[0].value, function, frame, item)
                decorated.append((_sort_key(key), index, item))
            if reverse:
                decorated.sort(key=lambda row: row[0], reverse=True)
            else:
                decorated.sort(key=lambda row: (row[0], row[1]))
            return ListValue(tuple(row[2] for row in decorated))
        if expr.name in AGGREGATES:
            if expr.args:
                raise RuntimeFailure(
                    Diagnostic(code="E05", message=f"{expr.name} expects 0 arguments", span=expr.span)
                )
            return _eval_aggregate(expr.name, receiver, expr.span, self.step)
        raise RuntimeFailure(
            Diagnostic(code="E03", message=f"unknown method {expr.name}", span=expr.span, target=expr.name)
        )


def _eval_builtin(name: str, args: list[Value], span: Span) -> Value:
    arity = BUILTINS[name]
    if len(args) != arity:
        raise RuntimeFailure(
            Diagnostic(code="E05", message=f"{name} expects {arity} arguments, got {len(args)}", span=span, target=name)
        )
    ints: list[int] = []
    for value in args:
        if not isinstance(value, IntValue):
            raise RuntimeFailure(
                Diagnostic(
                    code="E12",
                    message=f"{name} requires Int",
                    span=span,
                    expected="Int",
                    received=type_name(value),
                )
            )
        ints.append(value.value)
    if name == "abs":
        number = ints[0]
        return IntValue(number if number >= 0 else -number)
    if name == "min":
        return IntValue(ints[0] if ints[0] <= ints[1] else ints[1])
    return IntValue(ints[0] if ints[0] >= ints[1] else ints[1])


def _eval_aggregate(
    name: str,
    receiver: ListValue,
    span: Span,
    step: Callable[[Span | None], None],
) -> Value:
    if name == "sum":
        total = 0
        for item in receiver.items:
            step(span)
            if not isinstance(item, IntValue):
                raise RuntimeFailure(Diagnostic(code="E12", message="sum requires Int elements", span=span))
            total += item.value
        return IntValue(total)
    if name == "any":
        for item in receiver.items:
            step(span)
            if not isinstance(item, BoolValue):
                raise RuntimeFailure(Diagnostic(code="E12", message="any requires Bool elements", span=span))
            if item.value:
                return BoolValue(True)
        return BoolValue(False)
    for item in receiver.items:
        step(span)
        if not isinstance(item, BoolValue):
            raise RuntimeFailure(Diagnostic(code="E12", message="all requires Bool elements", span=span))
        if not item.value:
            return BoolValue(False)
    return BoolValue(True)


def _dedupe_diagnostics(diagnostics: list[Diagnostic]) -> list[Diagnostic]:
    seen: set[tuple] = set()
    unique: list[Diagnostic] = []
    for diagnostic in diagnostics:
        key = (
            diagnostic.code,
            diagnostic.message,
            diagnostic.owner,
            None if diagnostic.span is None else (diagnostic.span.start_offset, diagnostic.span.end_offset),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(diagnostic)
    return unique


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

    if type_name(left) != type_name(right) and not (
        isinstance(left, (ListValue, RecordValue)) and isinstance(right, type(left))
    ):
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
        return BoolValue(_equal(left, right))
    if op == "!=":
        return BoolValue(not _equal(left, right))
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


def _equal(left: Value, right: Value) -> bool:
    if isinstance(left, ListValue) and isinstance(right, ListValue):
        return len(left.items) == len(right.items) and all(_equal(a, b) for a, b in zip(left.items, right.items, strict=True))
    if isinstance(left, RecordValue) and isinstance(right, RecordValue):
        return left.name == right.name and left.fields == right.fields
    return left.value == right.value  # type: ignore[union-attr]


def _sort_key(value: Value) -> object:
    if isinstance(value, (IntValue, StrValue)):
        return value.value
    raise RuntimeFailure(Diagnostic(code="E12", message="sort key must be Int or Str"))


def _read_field(receiver: Value, name: str, span: Span) -> Value:
    if isinstance(receiver, ListValue) and name == "len":
        return IntValue(len(receiver.items))
    if isinstance(receiver, RecordValue):
        value = receiver.get(name)
        if value is None:
            raise RuntimeFailure(
                Diagnostic(code="E25", message=f"{receiver.name} has no field {name}", span=span, target=f"{receiver.name}.{name}")
            )
        return value
    raise RuntimeFailure(
        Diagnostic(code="E25", message=f"cannot read field {name} on {type_name(receiver)}", span=span, target=name)
    )


def _index(receiver: Value, index: Value, span: Span) -> Value:
    if not isinstance(receiver, ListValue) or not isinstance(index, IntValue):
        raise RuntimeFailure(Diagnostic(code="E12", message="index requires a list and Int", span=span))
    position = index.value if index.value >= 0 else len(receiver.items) + index.value
    if position < 0 or position >= len(receiver.items):
        raise RuntimeFailure(Diagnostic(code="E26", message="index out of range", span=span))
    return receiver.items[position]


def _bind_evaluated(
    callee: str,
    names: list[str],
    evaluated: list[tuple[ast.Arg, Value]],
    span: Span,
) -> dict[str, Value]:
    bound: dict[str, Value] = {}
    positional_index = 0
    seen_named = False
    for arg, value in evaluated:
        if arg.name is None:
            if seen_named:
                raise RuntimeFailure(
                    Diagnostic(code="E05", message="positional arguments must come before named arguments", span=arg.span)
                )
            if positional_index >= len(names):
                raise RuntimeFailure(
                    Diagnostic(code="E05", message=f"{callee} received too many arguments", span=span, target=callee)
                )
            bound[names[positional_index]] = value
            positional_index += 1
            continue
        seen_named = True
        if arg.name not in names:
            raise RuntimeFailure(Diagnostic(code="E05", message=f"unknown argument {arg.name}", span=arg.span, target=arg.name))
        if arg.name in bound:
            raise RuntimeFailure(Diagnostic(code="E05", message=f"duplicate argument {arg.name}", span=arg.span, target=arg.name))
        bound[arg.name] = value
    missing = [name for name in names if name not in bound]
    if missing:
        raise RuntimeFailure(
            Diagnostic(code="E05", message=f"{callee} missing arguments: {', '.join(missing)}", span=span, target=callee)
        )
    return bound
