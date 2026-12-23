from __future__ import annotations

from eve.ast import nodes as ast
from eve.core.graph import SemanticGraph, Symbol
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.runtime.builtins import AGGREGATES
from eve.types.infer import InferState, infer_state
from eve.types.model import Ty


def apply_rename(graph: SemanticGraph, edit: ast.Rename, program: ResolvedProgram) -> list[Diagnostic]:
    if edit.record not in graph.records:
        return [
            Diagnostic(
                code="E18",
                message=f"edit target {edit.record} is not declared",
                span=edit.span,
                target=edit.record,
            )
        ]
    record = graph.records[edit.record]
    field_names = [field.name for field in record.fields]
    if edit.old not in field_names:
        return [
            Diagnostic(
                code="E16",
                message=f"{edit.record} has no field {edit.old}",
                span=edit.span,
                target=f"{edit.record}.{edit.old}",
            )
        ]
    if edit.new == edit.old:
        return []
    if edit.new in field_names:
        return [
            Diagnostic(
                code="E02",
                message=f"rename collision: {edit.record}.{edit.new} already exists",
                span=edit.span,
                target=f"{edit.record}.{edit.new}",
            )
        ]
    if not edit.new[:1].islower() and not edit.new.startswith("_"):
        return [
            Diagnostic(
                code="E16",
                message=f"invalid field name {edit.new}",
                span=edit.span,
                target=edit.new,
            )
        ]

    state = infer_state(program)
    for function in graph.functions.values():
        _rewrite_function(state, function.decl, edit.record, edit.old, edit.new)

    for field in record.fields:
        if field.name == edit.old:
            field.name = edit.new
            break

    field_ids = graph.field_ids.setdefault(edit.record, {})
    symbol_id = field_ids.pop(edit.old, None)
    if symbol_id is not None:
        field_ids[edit.new] = symbol_id
        symbol = graph.symbols.get(symbol_id)
        if symbol is not None:
            symbol.name = edit.new
        else:
            graph.symbols[symbol_id] = Symbol(
                symbol_id=symbol_id,
                name=edit.new,
                kind="field",
                owner=edit.record,
                span=edit.span,
            )
    return []


def _rewrite_function(
    state: InferState,
    function: ast.FunctionDef,
    record: str,
    old: str,
    new: str,
) -> None:
    signature = state.signatures.get(function.name)
    env: dict[str, Ty] = {}
    defined: set[str] = set()
    if signature is not None:
        for name, ty in zip(signature.names, signature.params, strict=True):
            env[name] = ty
            defined.add(name)
    else:
        for param in function.params:
            defined.add(param.name)
    _rewrite_block(state, function.body.statements, env, defined, None, record, old, new)


def _rewrite_block(
    state: InferState,
    statements: list[ast.Stmt],
    env: dict[str, Ty],
    defined: set[str],
    implicit: Ty | None,
    record: str,
    old: str,
    new: str,
) -> None:
    current = set(defined)
    for stmt in statements:
        if isinstance(stmt, ast.Assign):
            _rewrite_expr(state, stmt.value, env, current, implicit, record, old, new)
            env[stmt.name] = _expr_type(state, stmt.value, env, current, implicit)
            current.add(stmt.name)
        elif isinstance(stmt, ast.Return):
            _rewrite_expr(state, stmt.value, env, current, implicit, record, old, new)
        elif isinstance(stmt, ast.If):
            _rewrite_expr(state, stmt.condition, env, current, implicit, record, old, new)
            _rewrite_block(state, stmt.then_block.statements, env, set(current), implicit, record, old, new)
            if stmt.else_block is not None:
                _rewrite_block(state, stmt.else_block.statements, env, set(current), implicit, record, old, new)
        elif isinstance(stmt, ast.While):
            _rewrite_expr(state, stmt.condition, env, current, implicit, record, old, new)
            _rewrite_block(state, stmt.body.statements, env, set(current), implicit, record, old, new)
        elif isinstance(stmt, ast.For):
            iterable = _expr_type(state, stmt.iterable, env, current, implicit)
            _rewrite_expr(state, stmt.iterable, env, current, implicit, record, old, new)
            chased = state.chase(iterable)
            elem = chased.elem if chased.kind == "List" and chased.elem is not None else state.fresh()
            previous = env.get(stmt.name)
            env[stmt.name] = elem
            body_defined = set(current)
            body_defined.add(stmt.name)
            _rewrite_block(state, stmt.body.statements, env, body_defined, implicit, record, old, new)
            if previous is None:
                env.pop(stmt.name, None)
            else:
                env[stmt.name] = previous


def _rewrite_expr(
    state: InferState,
    expr: ast.Expr,
    env: dict[str, Ty],
    defined: set[str],
    implicit: Ty | None,
    record: str,
    old: str,
    new: str,
) -> None:
    if isinstance(expr, ast.ImplicitField):
        if implicit is not None and _is_record(state, implicit, record) and expr.name == old:
            expr.name = new
        return
    if isinstance(expr, ast.Unary):
        _rewrite_expr(state, expr.operand, env, defined, implicit, record, old, new)
        return
    if isinstance(expr, ast.Binary):
        _rewrite_expr(state, expr.left, env, defined, implicit, record, old, new)
        _rewrite_expr(state, expr.right, env, defined, implicit, record, old, new)
        return
    if isinstance(expr, ast.ListLit):
        for item in expr.elements:
            _rewrite_expr(state, item, env, defined, implicit, record, old, new)
        return
    if isinstance(expr, ast.Index):
        _rewrite_expr(state, expr.receiver, env, defined, implicit, record, old, new)
        _rewrite_expr(state, expr.index, env, defined, implicit, record, old, new)
        return
    if isinstance(expr, ast.Call):
        if expr.callee_kind == "record" and expr.callee == record:
            for arg in expr.args:
                if arg.name == old:
                    arg.name = new
        for arg in expr.args:
            _rewrite_expr(state, arg.value, env, defined, implicit, record, old, new)
        return
    if isinstance(expr, ast.MethodCall):
        receiver_ty = _expr_type(state, expr.receiver, env, defined, implicit)
        _rewrite_expr(state, expr.receiver, env, defined, implicit, record, old, new)
        if expr.args is None:
            if _is_record(state, receiver_ty, record) and expr.name == old:
                expr.name = new
            return
        elem = _list_elem(state, receiver_ty)
        for index, arg in enumerate(expr.args):
            nested_implicit = implicit
            if expr.name in {"filter", "map", "sort"} and index == 0:
                nested_implicit = elem
            if (
                expr.name == "sort"
                and index == 1
                and isinstance(arg.value, ast.Name)
                and arg.value.name in {"asc", "desc"}
            ):
                continue
            _rewrite_expr(state, arg.value, env, defined, nested_implicit, record, old, new)


def _expr_type(
    state: InferState,
    expr: ast.Expr,
    env: dict[str, Ty],
    defined: set[str],
    implicit: Ty | None,
) -> Ty:
    if isinstance(expr, ast.IntLit):
        from eve.types.model import INT

        return INT
    if isinstance(expr, ast.BoolLit):
        from eve.types.model import BOOL

        return BOOL
    if isinstance(expr, ast.StrLit):
        from eve.types.model import STR

        return STR
    if isinstance(expr, ast.Name):
        return env.get(expr.name, state.fresh())
    if isinstance(expr, ast.ImplicitField):
        if implicit is None:
            return state.fresh()
        return _field_type(state, implicit, expr.name)
    if isinstance(expr, ast.Unary):
        from eve.types.model import INT

        return INT
    if isinstance(expr, ast.Binary):
        from eve.types.model import BOOL, INT, STR

        if expr.op in {"==", "!=", "<", "<=", ">", ">="}:
            return BOOL
        left = state.chase(_expr_type(state, expr.left, env, defined, implicit))
        if expr.op == "+" and left == STR:
            return STR
        return INT
    if isinstance(expr, ast.ListLit):
        from eve.types.model import list_of

        if not expr.elements:
            return list_of(state.fresh())
        return list_of(_expr_type(state, expr.elements[0], env, defined, implicit))
    if isinstance(expr, ast.Index):
        from eve.types.model import list_of

        receiver = state.chase(_expr_type(state, expr.receiver, env, defined, implicit))
        if receiver.kind == "List" and receiver.elem is not None:
            return receiver.elem
        return state.fresh()
    if isinstance(expr, ast.Call):
        from eve.types.model import INT, record_of

        if expr.callee_kind == "record":
            return record_of(expr.callee)
        if expr.callee in state.signatures:
            return state.signatures[expr.callee].result
        return INT
    if isinstance(expr, ast.MethodCall):
        from eve.types.model import BOOL, INT, list_of

        receiver = state.chase(_expr_type(state, expr.receiver, env, defined, implicit))
        if expr.args is None:
            if expr.name == "len":
                return INT
            return _field_type(state, receiver, expr.name)
        elem = _list_elem(state, receiver)
        if expr.name in {"append", "filter", "sort", "take"}:
            return receiver if receiver.kind == "List" else list_of(elem)
        if expr.name == "map" and expr.args:
            mapped = _expr_type(state, expr.args[0].value, env, defined, elem)
            return list_of(mapped)
        if expr.name in AGGREGATES:
            return INT if expr.name == "sum" else BOOL
        return state.fresh()
    return state.fresh()


def _field_type(state: InferState, receiver: Ty, name: str) -> Ty:
    chased = state.chase(receiver)
    if chased.kind == "Record":
        fields = state.records.get(chased.name, {})
        if name in fields:
            return fields[name]
    return state.fresh()


def _is_record(state: InferState, ty: Ty, record: str) -> bool:
    chased = state.chase(ty)
    return chased.kind == "Record" and chased.name == record


def _list_elem(state: InferState, ty: Ty) -> Ty:
    chased = state.chase(ty)
    if chased.kind == "List" and chased.elem is not None:
        return chased.elem
    return state.fresh()
