from __future__ import annotations

from dataclasses import dataclass, field, replace

from eve.ast import nodes as ast
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic, Span
from eve.runtime.builtins import AGGREGATES, BUILTINS
from eve.types.model import BOOL, INT, STR, Ty, from_annotation, list_of, record_of, var


@dataclass
class Signature:
    params: list[Ty]
    result: Ty
    names: list[str]


@dataclass
class InferState:
    next_var: int = 0
    subst: dict[int, Ty] = field(default_factory=dict)
    records: dict[str, dict[str, Ty]] = field(default_factory=dict)
    signatures: dict[str, Signature] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def fresh(self) -> Ty:
        self.next_var += 1
        return var(self.next_var)

    def chase(self, ty: Ty) -> Ty:
        seen: set[int] = set()
        while ty.kind == "Var" and ty.vid in self.subst:
            if ty.vid in seen:
                break
            seen.add(ty.vid)
            ty = self.subst[ty.vid]
        if ty.kind == "List" and ty.elem is not None:
            return list_of(self.chase(ty.elem))
        return ty

    def unify(self, left: Ty, right: Ty, span: Span | None, message: str) -> Ty:
        a = self.chase(left)
        b = self.chase(right)
        if a.kind == "Var" and b.kind == "Var" and a.vid == b.vid:
            return a
        if a.kind == "Var":
            if _occurs(a.vid, b, self):
                self.diagnostics.append(
                    Diagnostic(code="E12", message=message, span=span, expected=a.show(), received=b.show())
                )
                return a
            self.subst[a.vid] = b
            return b
        if b.kind == "Var":
            if _occurs(b.vid, a, self):
                self.diagnostics.append(
                    Diagnostic(code="E12", message=message, span=span, expected=b.show(), received=a.show())
                )
                return b
            self.subst[b.vid] = a
            return a
        if a.kind == "List" and b.kind == "List" and a.elem and b.elem:
            return list_of(self.unify(a.elem, b.elem, span, message))
        if a == b:
            return a
        self.diagnostics.append(
            Diagnostic(
                code="E12",
                message=message,
                span=span,
                expected=a.show(),
                received=b.show(),
            )
        )
        return a


def infer_program(
    program: ResolvedProgram,
    only: set[str] | None = None,
    attach: bool = True,
) -> ResolvedProgram:
    state, signatures = _infer(program, only)
    if not attach:
        program = ResolvedProgram(
            module=program.module,
            functions=program.functions,
            records=program.records,
            diagnostics=list(state.diagnostics),
            resolve_diagnostics=list(program.resolve_diagnostics),
            revision=program.revision,
            graph=program.graph,
            pending_references=program.pending_references,
            signatures=signatures,
            failed_publication=program.failed_publication,
        )
        return program
    program.diagnostics = _dedupe(list(program.resolve_diagnostics or program.diagnostics) + state.diagnostics)
    program.signatures = signatures
    return program


def infer_closure(program: ResolvedProgram, names: set[str]) -> list[Diagnostic]:
    state, _signatures = _infer(program, names)
    return list(state.diagnostics)


def infer_state(program: ResolvedProgram) -> InferState:
    state, _signatures = _infer(program, None)
    return state


def _infer(program: ResolvedProgram, only: set[str] | None) -> tuple[InferState, dict[str, Signature]]:
    state = InferState()
    known_records = set(program.records)
    for record in program.records.values():
        fields: dict[str, Ty] = {}
        for item in record.fields:
            _require_type_name(state, item.type_expr.name, known_records, item.span)
            fields[item.name] = from_annotation(item.type_expr.name, item.type_expr.list_depth)
        state.records[record.name] = fields

    selected = [
        function
        for function in program.functions.values()
        if only is None or function.name in only
    ]
    for function in selected:
        params: list[Ty] = []
        names: list[str] = []
        for param in function.decl.params:
            names.append(param.name)
            if param.type_expr is None:
                params.append(state.fresh())
            else:
                before = len(state.diagnostics)
                _require_type_name(state, param.type_expr.name, known_records, param.span)
                for index in range(before, len(state.diagnostics)):
                    if state.diagnostics[index].owner is None:
                        state.diagnostics[index] = replace(state.diagnostics[index], owner=function.name)
                params.append(from_annotation(param.type_expr.name, param.type_expr.list_depth))
        state.signatures[function.name] = Signature(params=params, result=state.fresh(), names=names)

    for function in selected:
        before = len(state.diagnostics)
        _infer_function(state, function.decl)
        for index in range(before, len(state.diagnostics)):
            if state.diagnostics[index].owner is None:
                state.diagnostics[index] = replace(state.diagnostics[index], owner=function.name)

    for function in selected:
        signature = state.signatures[function.name]
        if function.has_hole or _depends_on_hole(program, function.name, allowed=only):
            signature.params = [state.chase(ty) for ty in signature.params]
            signature.result = state.chase(signature.result)
            continue
        for name, ty in zip(signature.names, signature.params, strict=True):
            chased = state.chase(ty)
            if _has_var(chased):
                state.diagnostics.append(
                    Diagnostic(
                        code="E24",
                        message=f"cannot infer type of {function.name}.{name}; add an annotation",
                        span=function.decl.span,
                        target=f"{function.name}.{name}",
                        owner=function.name,
                    )
                )
        result = state.chase(signature.result)
        if _has_var(result) and not function.has_hole:
            state.diagnostics.append(
                Diagnostic(
                    code="E24",
                    message=f"cannot infer return type of {function.name}; add an annotation",
                    span=function.decl.span,
                    target=function.name,
                    owner=function.name,
                )
            )
        signature.params = [state.chase(ty) for ty in signature.params]
        signature.result = result

    signatures = {
        name: Signature(
            params=[state.chase(ty) for ty in sig.params],
            result=state.chase(sig.result),
            names=list(sig.names),
        )
        for name, sig in state.signatures.items()
    }
    return state, signatures


def _infer_function(state: InferState, decl: ast.FunctionDef) -> None:
    signature = state.signatures[decl.name]
    env = {name: ty for name, ty in zip(signature.names, signature.params, strict=True)}
    defined = set(signature.names)
    returns, defined_after = _infer_block(
        state, decl.body.statements, env, defined, signature.result, implicit=None
    )
    if not returns and not _has_hole(decl.body.statements):
        state.diagnostics.append(
            Diagnostic(
                code="E23",
                message=f"{decl.name} finished without returning a value",
                span=decl.span,
                target=decl.name,
            )
        )
    signature.result = state.chase(signature.result)


def _infer_block(
    state: InferState,
    statements: list[ast.Stmt],
    env: dict[str, Ty],
    defined: set[str],
    return_type: Ty,
    implicit: Ty | None,
) -> tuple[bool, set[str]]:
    current = set(defined)
    returned = False
    for stmt in statements:
        if returned:
            break
        if isinstance(stmt, ast.Hole):
            continue
        if isinstance(stmt, ast.Assign):
            ty = _infer_expr(state, stmt.value, env, current, implicit)
            if stmt.name in env:
                state.unify(env[stmt.name], ty, stmt.span, f"cannot reassign {stmt.name} with a different type")
            else:
                env[stmt.name] = ty
            current.add(stmt.name)
            continue
        if isinstance(stmt, ast.Return):
            ty = _infer_expr(state, stmt.value, env, current, implicit)
            state.unify(return_type, ty, stmt.span, "return type mismatch")
            returned = True
            continue
        if isinstance(stmt, ast.If):
            cond = _infer_expr(state, stmt.condition, env, current, implicit)
            state.unify(cond, BOOL, stmt.condition.span, "if condition must be Bool")
            then_ret, then_def = _infer_block(
                state, stmt.then_block.statements, env, set(current), return_type, implicit
            )
            if stmt.else_block is None:
                else_ret, else_def = False, set(current)
            else:
                else_ret, else_def = _infer_block(
                    state, stmt.else_block.statements, env, set(current), return_type, implicit
                )
            if then_ret and else_ret:
                returned = True
            elif then_ret:
                current = else_def
            elif else_ret:
                current = then_def
            else:
                current = then_def & else_def
            # merge env types for names defined on both continuing paths
            continue
        if isinstance(stmt, ast.While):
            cond = _infer_expr(state, stmt.condition, env, current, implicit)
            state.unify(cond, BOOL, stmt.condition.span, "while condition must be Bool")
            _infer_block(state, stmt.body.statements, env, set(current), return_type, implicit)
            continue
        if isinstance(stmt, ast.For):
            iterable = state.chase(_infer_expr(state, stmt.iterable, env, current, implicit))
            if iterable.kind == "Var":
                elem = state.fresh()
                state.unify(iterable, list_of(elem), stmt.span, "for requires a list")
                iterable = list_of(elem)
            if iterable.kind != "List" or iterable.elem is None:
                state.diagnostics.append(
                    Diagnostic(
                        code="E12",
                        message="for requires a list",
                        span=stmt.iterable.span,
                        received=iterable.show(),
                    )
                )
                elem = state.fresh()
            else:
                elem = iterable.elem
            if stmt.name in current:
                state.diagnostics.append(
                    Diagnostic(
                        code="E02",
                        message=f"loop variable {stmt.name} shadows an existing local",
                        span=stmt.span,
                        target=stmt.name,
                    )
                )
            previous = env.get(stmt.name)
            env[stmt.name] = elem
            body_defined = set(current)
            body_defined.add(stmt.name)
            _infer_block(state, stmt.body.statements, env, body_defined, return_type, implicit)
            if previous is None:
                env.pop(stmt.name, None)
            else:
                env[stmt.name] = previous
            continue
    return returned, current


def _infer_expr(
    state: InferState,
    expr: ast.Expr,
    env: dict[str, Ty],
    defined: set[str],
    implicit: Ty | None,
) -> Ty:
    if isinstance(expr, ast.IntLit):
        return INT
    if isinstance(expr, ast.BoolLit):
        return BOOL
    if isinstance(expr, ast.StrLit):
        return STR
    if isinstance(expr, ast.Name):
        if expr.name not in defined or expr.name not in env:
            state.diagnostics.append(
                Diagnostic(code="E03", message=f"undefined name {expr.name}", span=expr.span, target=expr.name)
            )
            return state.fresh()
        return env[expr.name]
    if isinstance(expr, ast.ImplicitField):
        if implicit is None:
            state.diagnostics.append(
                Diagnostic(
                    code="E27",
                    message=f"implicit field .{expr.name} requires filter, map, or sort",
                    span=expr.span,
                    target=expr.name,
                )
            )
            return state.fresh()
        return _field_type(state, implicit, expr.name, expr.span)
    if isinstance(expr, ast.Unary):
        operand = _infer_expr(state, expr.operand, env, defined, implicit)
        state.unify(operand, INT, expr.span, "unary minus requires Int")
        return INT
    if isinstance(expr, ast.Binary):
        left = _infer_expr(state, expr.left, env, defined, implicit)
        right = _infer_expr(state, expr.right, env, defined, implicit)
        if expr.op == "+":
            left_c = state.chase(left)
            if left_c.kind == "Var":
                state.unify(left, right, expr.span, "operands of + must have the same type")
                return state.chase(left)
            if left_c == STR:
                state.unify(right, STR, expr.span, "operator + requires two Str or two Int")
                return STR
            state.unify(left, INT, expr.span, "operator + requires two Str or two Int")
            state.unify(right, INT, expr.span, "operator + requires two Str or two Int")
            return INT
        if expr.op in {"-", "*", "//", "%"}:
            state.unify(left, INT, expr.span, f"operator {expr.op} requires Int")
            state.unify(right, INT, expr.span, f"operator {expr.op} requires Int")
            return INT
        state.unify(left, right, expr.span, f"cannot compare values of different types")
        if expr.op in {"<", "<=", ">", ">="}:
            chased = state.chase(left)
            if chased.kind not in {"Int", "Str", "Var"}:
                state.diagnostics.append(
                    Diagnostic(
                        code="E12",
                        message=f"operator {expr.op} requires Int or Str",
                        span=expr.span,
                        received=chased.show(),
                    )
                )
        return BOOL
    if isinstance(expr, ast.ListLit):
        elem = state.fresh()
        for item in expr.elements:
            state.unify(elem, _infer_expr(state, item, env, defined, implicit), item.span, "list elements must share one type")
        return list_of(elem)
    if isinstance(expr, ast.Call):
        return _infer_call(state, expr, env, defined, implicit)
    if isinstance(expr, ast.MethodCall):
        return _infer_method(state, expr, env, defined, implicit)
    if isinstance(expr, ast.Index):
        receiver = state.chase(_infer_expr(state, expr.receiver, env, defined, implicit))
        index = _infer_expr(state, expr.index, env, defined, implicit)
        state.unify(index, INT, expr.index.span, "index must be Int")
        if receiver.kind == "Var":
            elem = state.fresh()
            state.unify(receiver, list_of(elem), expr.span, "index requires a list")
            return elem
        if receiver.kind != "List" or receiver.elem is None:
            state.diagnostics.append(
                Diagnostic(code="E12", message="index requires a list", span=expr.span, received=receiver.show())
            )
            return state.fresh()
        return receiver.elem
    return state.fresh()


def _infer_call(
    state: InferState,
    expr: ast.Call,
    env: dict[str, Ty],
    defined: set[str],
    implicit: Ty | None,
) -> Ty:
    arg_types = [_infer_expr(state, arg.value, env, defined, implicit) for arg in expr.args]
    if expr.callee_kind == "record":
        fields = state.records.get(expr.callee)
        if fields is None:
            state.diagnostics.append(
                Diagnostic(code="E03", message=f"undefined record {expr.callee}", span=expr.span, target=expr.callee)
            )
            return state.fresh()
        bound = _bind_args(state, expr, list(fields), list(fields.values()), arg_types)
        for name, expected in fields.items():
            if name in bound:
                state.unify(bound[name], expected, expr.span, f"field {expr.callee}.{name} has the wrong type")
        return record_of(expr.callee)
    if expr.callee_kind == "builtin" or (expr.callee in BUILTINS and expr.callee not in state.signatures):
        arity = BUILTINS[expr.callee]
        if len(expr.args) != arity:
            state.diagnostics.append(
                Diagnostic(
                    code="E05",
                    message=f"{expr.callee} expects {arity} arguments, got {len(expr.args)}",
                    span=expr.span,
                    target=expr.callee,
                )
            )
        for arg_ty in arg_types:
            state.unify(arg_ty, INT, expr.span, f"{expr.callee} requires Int")
        return INT
    signature = state.signatures.get(expr.callee)
    if signature is None:
        return state.fresh()
    bound = _bind_args(state, expr, signature.names, signature.params, arg_types)
    for name, expected in zip(signature.names, signature.params, strict=True):
        if name in bound:
            state.unify(bound[name], expected, expr.span, f"argument {name} has the wrong type")
    return signature.result


def _bind_args(
    state: InferState,
    expr: ast.Call,
    names: list[str],
    types: list[Ty],
    arg_types: list[Ty],
) -> dict[str, Ty]:
    bound: dict[str, Ty] = {}
    positional = [arg for arg in expr.args if arg.name is None]
    named = [arg for arg in expr.args if arg.name is not None]
    if any(arg.name is None for arg in expr.args[len(positional) :]):
        # named args must follow positional args
        if any(arg.name is not None for arg in expr.args[: len(expr.args) - len(named)]):
            pass
    seen_named = False
    for arg in expr.args:
        if arg.name is None and seen_named:
            state.diagnostics.append(
                Diagnostic(code="E05", message="positional arguments must come before named arguments", span=arg.span)
            )
        if arg.name is not None:
            seen_named = True
    if len(positional) > len(names):
        state.diagnostics.append(
            Diagnostic(
                code="E05",
                message=f"{expr.callee} expects {len(names)} arguments, got {len(expr.args)}",
                span=expr.span,
                target=expr.callee,
            )
        )
    for index, arg in enumerate(positional):
        if index < len(names):
            bound[names[index]] = arg_types[expr.args.index(arg)]
    type_by_arg = {id(arg): ty for arg, ty in zip(expr.args, arg_types, strict=True)}
    for arg in named:
        assert arg.name is not None
        if arg.name not in names:
            state.diagnostics.append(
                Diagnostic(code="E05", message=f"unknown argument {arg.name}", span=arg.span, target=arg.name)
            )
            continue
        if arg.name in bound:
            state.diagnostics.append(
                Diagnostic(code="E05", message=f"duplicate argument {arg.name}", span=arg.span, target=arg.name)
            )
            continue
        bound[arg.name] = type_by_arg[id(arg)]
    missing = [name for name in names if name not in bound]
    if missing:
        state.diagnostics.append(
            Diagnostic(
                code="E05",
                message=f"{expr.callee} missing arguments: {', '.join(missing)}",
                span=expr.span,
                target=expr.callee,
            )
        )
    return bound


def _infer_method(
    state: InferState,
    expr: ast.MethodCall,
    env: dict[str, Ty],
    defined: set[str],
    implicit: Ty | None,
) -> Ty:
    receiver = state.chase(_infer_expr(state, expr.receiver, env, defined, implicit))
    if expr.args is None:
        if expr.name == "len":
            if receiver.kind == "Var":
                elem = state.fresh()
                state.unify(receiver, list_of(elem), expr.span, "len requires a list")
                return INT
            if receiver.kind == "List":
                return INT
        return _field_type(state, receiver, expr.name, expr.span)
    if receiver.kind == "Var":
        elem = state.fresh()
        state.unify(receiver, list_of(elem), expr.span, "collection operation requires a list")
        receiver = list_of(elem)
    if receiver.kind != "List" or receiver.elem is None:
        # field access with args is invalid
        state.diagnostics.append(
            Diagnostic(
                code="E12",
                message=f"{expr.name} requires a list receiver",
                span=expr.span,
                received=receiver.show(),
            )
        )
        return state.fresh()
    elem = receiver.elem
    if expr.name == "append":
        if len(expr.args) != 1:
            state.diagnostics.append(Diagnostic(code="E05", message="append expects 1 argument", span=expr.span))
        else:
            state.unify(_infer_expr(state, expr.args[0].value, env, defined, implicit), elem, expr.span, "append type mismatch")
        return receiver
    if expr.name == "take":
        if len(expr.args) != 1:
            state.diagnostics.append(Diagnostic(code="E05", message="take expects 1 argument", span=expr.span))
        else:
            state.unify(_infer_expr(state, expr.args[0].value, env, defined, implicit), INT, expr.span, "take requires Int")
        return receiver
    if expr.name == "filter":
        if len(expr.args) != 1:
            state.diagnostics.append(Diagnostic(code="E05", message="filter expects 1 argument", span=expr.span))
        else:
            pred = _infer_expr(state, expr.args[0].value, env, defined, implicit=elem)
            state.unify(pred, BOOL, expr.span, "filter requires Bool")
        return receiver
    if expr.name == "map":
        if len(expr.args) != 1:
            state.diagnostics.append(Diagnostic(code="E05", message="map expects 1 argument", span=expr.span))
            return list_of(state.fresh())
        mapped = _infer_expr(state, expr.args[0].value, env, defined, implicit=elem)
        return list_of(mapped)
    if expr.name == "sort":
        if not expr.args:
            state.diagnostics.append(Diagnostic(code="E05", message="sort expects a key", span=expr.span))
            return receiver
        key = _infer_expr(state, expr.args[0].value, env, defined, implicit=elem)
        chased = state.chase(key)
        if chased.kind not in {"Int", "Str", "Var"}:
            state.diagnostics.append(
                Diagnostic(code="E12", message="sort key must be Int or Str", span=expr.span, received=chased.show())
            )
        if len(expr.args) == 2:
            direction = expr.args[1].value
            if not isinstance(direction, ast.Name) or direction.name not in {"asc", "desc"}:
                state.diagnostics.append(
                    Diagnostic(code="E12", message="sort direction must be asc or desc", span=expr.span)
                )
        elif len(expr.args) > 2:
            state.diagnostics.append(Diagnostic(code="E05", message="sort expects a key and optional direction", span=expr.span))
        return receiver
    if expr.name in AGGREGATES:
        if expr.args:
            state.diagnostics.append(
                Diagnostic(code="E05", message=f"{expr.name} expects 0 arguments", span=expr.span)
            )
        expected = INT if expr.name == "sum" else BOOL
        state.unify(elem, expected, expr.span, f"{expr.name} requires {expected.show()} elements")
        return expected
    state.diagnostics.append(
        Diagnostic(code="E03", message=f"unknown method {expr.name}", span=expr.span, target=expr.name)
    )
    return state.fresh()


def _field_type(state: InferState, receiver: Ty, name: str, span: Span) -> Ty:
    chased = state.chase(receiver)
    if chased.kind == "List" and name == "len":
        return INT
    if chased.kind == "Record":
        fields = state.records.get(chased.name, {})
        if name not in fields:
            state.diagnostics.append(
                Diagnostic(
                    code="E25",
                    message=f"{chased.name} has no field {name}",
                    span=span,
                    target=f"{chased.name}.{name}",
                )
            )
            return state.fresh()
        return fields[name]
    if chased.kind == "Var":
        return state.fresh()
    state.diagnostics.append(
        Diagnostic(code="E25", message=f"cannot read field {name} on {chased.show()}", span=span, target=name)
    )
    return state.fresh()


def _depends_on_hole(
    program: ResolvedProgram,
    name: str,
    seen: set[str] | None = None,
    allowed: set[str] | None = None,
) -> bool:
    seen = set() if seen is None else seen
    if name in seen or name not in program.functions:
        return False
    if allowed is not None and name not in allowed:
        return False
    seen.add(name)
    function = program.functions[name]
    if function.has_hole:
        return True
    return any(_depends_on_hole(program, callee, seen, allowed) for callee in function.calls)


def _require_type_name(state: InferState, name: str, records: set[str], span: Span) -> None:
    if name in {"Int", "Bool", "Str"} or name in records:
        return
    state.diagnostics.append(
        Diagnostic(code="E03", message=f"undefined type {name}", span=span, target=name)
    )


def _occurs(vid: int, ty: Ty, state: InferState) -> bool:
    chased = ty
    seen: set[int] = set()
    while chased.kind == "Var" and chased.vid in state.subst:
        if chased.vid in seen:
            break
        seen.add(chased.vid)
        chased = state.subst[chased.vid]
    if chased.kind == "Var":
        return chased.vid == vid
    if chased.kind == "List" and chased.elem is not None:
        return _occurs(vid, chased.elem, state)
    return False


def _has_var(ty: Ty) -> bool:
    if ty.kind == "Var":
        return True
    if ty.kind == "List" and ty.elem is not None:
        return _has_var(ty.elem)
    return False


def _has_hole(statements: list[ast.Stmt]) -> bool:
    for stmt in statements:
        if isinstance(stmt, ast.Hole):
            return True
        if isinstance(stmt, ast.If):
            if _has_hole(stmt.then_block.statements):
                return True
            if stmt.else_block and _has_hole(stmt.else_block.statements):
                return True
        if isinstance(stmt, ast.While) and _has_hole(stmt.body.statements):
            return True
        if isinstance(stmt, ast.For) and _has_hole(stmt.body.statements):
            return True
    return False


def _dedupe(diagnostics: list[Diagnostic]) -> list[Diagnostic]:
    seen: set[tuple] = set()
    unique: list[Diagnostic] = []
    for diagnostic in diagnostics:
        key = (
            diagnostic.code,
            diagnostic.message,
            None if diagnostic.span is None else (diagnostic.span.start_offset, diagnostic.span.end_offset),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(diagnostic)
    return unique
