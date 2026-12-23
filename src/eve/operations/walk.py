from __future__ import annotations

from collections.abc import Iterator

from eve.ast import nodes as ast


def iter_statements(statements: list[ast.Stmt]) -> Iterator[ast.Stmt]:
    for stmt in statements:
        yield stmt
        yield from iter_nested_statements(stmt)


def iter_nested_statements(stmt: ast.Stmt) -> Iterator[ast.Stmt]:
    if isinstance(stmt, ast.If):
        yield from iter_statements(stmt.then_block.statements)
        if stmt.else_block is not None:
            yield from iter_statements(stmt.else_block.statements)
    elif isinstance(stmt, ast.While):
        yield from iter_statements(stmt.body.statements)
    elif isinstance(stmt, ast.For):
        yield from iter_statements(stmt.body.statements)


def iter_stmt_exprs(stmt: ast.Stmt) -> Iterator[ast.Expr]:
    if isinstance(stmt, ast.Assign):
        yield from iter_expr(stmt.value)
    elif isinstance(stmt, ast.Return):
        yield from iter_expr(stmt.value)
    elif isinstance(stmt, ast.If):
        yield from iter_expr(stmt.condition)
    elif isinstance(stmt, ast.While):
        yield from iter_expr(stmt.condition)
    elif isinstance(stmt, ast.For):
        yield from iter_expr(stmt.iterable)


def iter_function_exprs(fn: ast.FunctionDef) -> Iterator[ast.Expr]:
    for stmt in iter_statements(fn.body.statements):
        yield from iter_stmt_exprs(stmt)


def iter_expr(expr: ast.Expr) -> Iterator[ast.Expr]:
    yield expr
    if isinstance(expr, ast.Unary):
        yield from iter_expr(expr.operand)
    elif isinstance(expr, ast.Binary):
        yield from iter_expr(expr.left)
        yield from iter_expr(expr.right)
    elif isinstance(expr, ast.Call):
        for arg in expr.args:
            yield from iter_expr(arg.value)
    elif isinstance(expr, ast.MethodCall):
        yield from iter_expr(expr.receiver)
        if expr.args:
            for arg in expr.args:
                yield from iter_expr(arg.value)
    elif isinstance(expr, ast.Index):
        yield from iter_expr(expr.receiver)
        yield from iter_expr(expr.index)
    elif isinstance(expr, ast.ListLit):
        for item in expr.elements:
            yield from iter_expr(item)


def iter_nodes(fn: ast.FunctionDef) -> Iterator[ast.Node]:
    yield fn
    yield fn.body
    for param in fn.params:
        yield param
        if param.type_expr is not None:
            yield param.type_expr
    for stmt in iter_statements(fn.body.statements):
        yield stmt
        if isinstance(stmt, ast.If):
            yield stmt.then_block
            if stmt.else_block is not None:
                yield stmt.else_block
        elif isinstance(stmt, ast.While):
            yield stmt.body
        elif isinstance(stmt, ast.For):
            yield stmt.body
        for expr in iter_stmt_exprs(stmt):
            yield expr
            if isinstance(expr, ast.Call):
                yield from expr.args
            elif isinstance(expr, ast.MethodCall) and expr.args:
                yield from expr.args


def find_node(graph_functions: dict[str, ast.FunctionDef], node_id: str) -> ast.Node | None:
    for function in graph_functions.values():
        for node in iter_nodes(function):
            if node.node_id == node_id:
                return node
    return None
