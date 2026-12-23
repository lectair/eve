from __future__ import annotations

import json

from eve.ast import nodes as ast
from eve.core.program import ResolvedProgram
from eve.parser.strings import has_unpaired_surrogate

# Precedence follows specification §8.1. Higher values bind tighter.
_PREC_COMPARE = 1
_PREC_SUM = 2
_PREC_PRODUCT = 3
_PREC_UNARY = 4
_PREC_POSTFIX = 5
_PREC_ATOM = 6

_COMPARE_OPS = {"==", "!=", "<", "<=", ">", ">="}
_SUM_OPS = {"+", "-"}
_PRODUCT_OPS = {"*", "//", "%"}


class ConsolidateError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def consolidate(program: ResolvedProgram) -> str:
    if program.failed_publication:
        raise ConsolidateError("cannot export a failed publication")
    if program.pending_references:
        raise ConsolidateError("cannot consolidate pending references")
    if program.diagnostics:
        raise ConsolidateError("cannot consolidate a semantically invalid program")
    integrity = [diagnostic for diagnostic in program.diagnostics if diagnostic.owner is None]
    if integrity:
        raise ConsolidateError("cannot consolidate a program with structural diagnostics")
    chunks: list[str] = []
    for record in program.records.values():
        chunks.append(_record(record))
    for function in program.functions.values():
        if function.has_hole:
            raise ConsolidateError(f"cannot consolidate unresolved hole in {function.name}")
        chunks.append(_function(function.decl))
    text = "\n\n".join(chunks) + ("\n" if chunks else "")
    text.encode("utf-8")
    return text


def export_program(program: ResolvedProgram) -> str:
    return consolidate(program)


def _record(record: ast.RecordDef) -> str:
    fields = ", ".join(f"{field.name}:{_type(field.type_expr)}" for field in record.fields)
    return f"{record.name}({fields})"


def _type(type_expr: ast.TypeExpr) -> str:
    return type_expr.name + "[]" * type_expr.list_depth


def _function(fn: ast.FunctionDef) -> str:
    params = ", ".join(_param(param) for param in fn.params)
    if fn.compact and len(fn.body.statements) == 1 and isinstance(fn.body.statements[0], ast.Return):
        return f"{fn.name}({params}) = {_expr(fn.body.statements[0].value)}"
    lines = [f"fn {fn.name}({params})"]
    lines.extend(_stmt(stmt, 1) for stmt in fn.body.statements)
    return "\n".join(lines)


def _param(param: ast.Param) -> str:
    if param.type_expr is None:
        return param.name
    return f"{param.name}:{_type(param.type_expr)}"


def _stmt(stmt: ast.Stmt, indent: int) -> str:
    pad = "    " * indent
    if isinstance(stmt, ast.Assign):
        return f"{pad}{stmt.name} = {_expr(stmt.value)}"
    if isinstance(stmt, ast.Return):
        return f"{pad}return {_expr(stmt.value)}"
    if isinstance(stmt, ast.Hole):
        return f"{pad}?{stmt.name}"
    if isinstance(stmt, ast.If):
        lines = [f"{pad}if {_expr(stmt.condition)}"]
        lines.extend(_stmt(inner, indent + 1) for inner in stmt.then_block.statements)
        if stmt.else_block is not None:
            lines.append(f"{pad}else")
            lines.extend(_stmt(inner, indent + 1) for inner in stmt.else_block.statements)
        return "\n".join(lines)
    if isinstance(stmt, ast.While):
        lines = [f"{pad}while {_expr(stmt.condition)}"]
        lines.extend(_stmt(inner, indent + 1) for inner in stmt.body.statements)
        return "\n".join(lines)
    if isinstance(stmt, ast.For):
        lines = [f"{pad}for {stmt.name} in {_expr(stmt.iterable)}"]
        lines.extend(_stmt(inner, indent + 1) for inner in stmt.body.statements)
        return "\n".join(lines)
    raise ConsolidateError(f"cannot consolidate statement {stmt.kind}")


def _expr(expr: ast.Expr, minimum: int = 0) -> str:
    text, precedence = _emit(expr)
    if precedence < minimum:
        return f"({text})"
    return text


def _emit(expr: ast.Expr) -> tuple[str, int]:
    if isinstance(expr, ast.IntLit):
        return str(expr.value), _PREC_ATOM
    if isinstance(expr, ast.BoolLit):
        return ("true" if expr.value else "false"), _PREC_ATOM
    if isinstance(expr, ast.StrLit):
        # Parser decodes strings with json.loads. Keep UTF-8 and JSON escapes.
        if has_unpaired_surrogate(expr.value):
            raise ConsolidateError("cannot consolidate unpaired Unicode surrogate")
        encoded = json.dumps(expr.value, ensure_ascii=False)
        encoded.encode("utf-8")
        return encoded, _PREC_ATOM
    if isinstance(expr, ast.Name):
        return expr.name, _PREC_ATOM
    if isinstance(expr, ast.ImplicitField):
        return f".{expr.name}", _PREC_ATOM
    if isinstance(expr, ast.Unary):
        return f"-{_expr(expr.operand, _PREC_UNARY)}", _PREC_UNARY
    if isinstance(expr, ast.Binary):
        precedence = _binary_precedence(expr.op)
        # Comparisons do not chain. Arithmetic is left-associative.
        left_min = precedence + 1 if expr.op in _COMPARE_OPS else precedence
        left = _expr(expr.left, left_min)
        right = _expr(expr.right, precedence + 1)
        return f"{left} {expr.op} {right}", precedence
    if isinstance(expr, ast.Call):
        args = ", ".join(_arg(arg) for arg in expr.args)
        return f"{expr.callee}({args})", _PREC_ATOM
    if isinstance(expr, ast.MethodCall):
        receiver = _expr(expr.receiver, _PREC_POSTFIX)
        if expr.args is None:
            return f"{receiver}.{expr.name}", _PREC_POSTFIX
        args = ", ".join(_arg(arg) for arg in expr.args)
        return f"{receiver}.{expr.name}({args})", _PREC_POSTFIX
    if isinstance(expr, ast.Index):
        receiver = _expr(expr.receiver, _PREC_POSTFIX)
        return f"{receiver}[{_expr(expr.index)}]", _PREC_POSTFIX
    if isinstance(expr, ast.ListLit):
        return "[" + ", ".join(_expr(item) for item in expr.elements) + "]", _PREC_ATOM
    raise ConsolidateError(f"cannot consolidate expression {expr.kind}")


def _binary_precedence(op: str) -> int:
    if op in _PRODUCT_OPS:
        return _PREC_PRODUCT
    if op in _SUM_OPS:
        return _PREC_SUM
    if op in _COMPARE_OPS:
        return _PREC_COMPARE
    raise ConsolidateError(f"cannot consolidate operator {op}")


def _arg(arg: ast.Arg) -> str:
    if arg.name is None:
        return _expr(arg.value)
    return f"{arg.name}: {_expr(arg.value)}"
