from __future__ import annotations

from eve.ast import nodes as ast
from eve.core.program import ResolvedProgram


class ConsolidateError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def consolidate(program: ResolvedProgram) -> str:
    if program.pending_references:
        raise ConsolidateError("cannot consolidate pending references")
    chunks: list[str] = []
    for record in program.records.values():
        chunks.append(_record(record))
    for function in program.functions.values():
        if function.has_hole:
            raise ConsolidateError(f"cannot consolidate unresolved hole in {function.name}")
        chunks.append(_function(function.decl))
    return "\n\n".join(chunks) + ("\n" if chunks else "")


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


def _expr(expr: ast.Expr) -> str:
    if isinstance(expr, ast.IntLit):
        return str(expr.value)
    if isinstance(expr, ast.BoolLit):
        return "true" if expr.value else "false"
    if isinstance(expr, ast.StrLit):
        escaped = expr.value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(expr, ast.Name):
        return expr.name
    if isinstance(expr, ast.ImplicitField):
        return f".{expr.name}"
    if isinstance(expr, ast.Unary):
        return f"-{_expr(expr.operand)}"
    if isinstance(expr, ast.Binary):
        return f"{_expr(expr.left)} {expr.op} {_expr(expr.right)}"
    if isinstance(expr, ast.Call):
        args = ", ".join(_arg(arg) for arg in expr.args)
        return f"{expr.callee}({args})"
    if isinstance(expr, ast.MethodCall):
        if expr.args is None:
            return f"{_expr(expr.receiver)}.{expr.name}"
        args = ", ".join(_arg(arg) for arg in expr.args)
        return f"{_expr(expr.receiver)}.{expr.name}({args})"
    if isinstance(expr, ast.Index):
        return f"{_expr(expr.receiver)}[{_expr(expr.index)}]"
    if isinstance(expr, ast.ListLit):
        return "[" + ", ".join(_expr(item) for item in expr.elements) + "]"
    raise ConsolidateError(f"cannot consolidate expression {expr.kind}")


def _arg(arg: ast.Arg) -> str:
    if arg.name is None:
        return _expr(arg.value)
    return f"{arg.name}: {_expr(arg.value)}"
