from __future__ import annotations

from eve.ast import nodes as ast


def clone_expr(expr: ast.Expr) -> ast.Expr:
    if isinstance(expr, ast.IntLit):
        return ast.IntLit(span=expr.span, value=expr.value)
    if isinstance(expr, ast.StrLit):
        return ast.StrLit(span=expr.span, value=expr.value)
    if isinstance(expr, ast.BoolLit):
        return ast.BoolLit(span=expr.span, value=expr.value)
    if isinstance(expr, ast.Name):
        return ast.Name(span=expr.span, name=expr.name)
    if isinstance(expr, ast.ImplicitField):
        return ast.ImplicitField(span=expr.span, name=expr.name)
    if isinstance(expr, ast.Unary):
        return ast.Unary(span=expr.span, op=expr.op, operand=clone_expr(expr.operand))
    if isinstance(expr, ast.Binary):
        return ast.Binary(
            span=expr.span,
            op=expr.op,
            left=clone_expr(expr.left),
            right=clone_expr(expr.right),
        )
    if isinstance(expr, ast.Call):
        return ast.Call(
            span=expr.span,
            callee=expr.callee,
            args=[clone_arg(arg) for arg in expr.args],
            callee_kind=expr.callee_kind,
        )
    if isinstance(expr, ast.MethodCall):
        args = None if expr.args is None else [clone_arg(arg) for arg in expr.args]
        return ast.MethodCall(
            span=expr.span,
            receiver=clone_expr(expr.receiver),
            name=expr.name,
            args=args,
        )
    if isinstance(expr, ast.Index):
        return ast.Index(span=expr.span, receiver=clone_expr(expr.receiver), index=clone_expr(expr.index))
    if isinstance(expr, ast.ListLit):
        return ast.ListLit(span=expr.span, elements=[clone_expr(item) for item in expr.elements])
    raise TypeError(f"cannot clone expression {type(expr)!r}")


def clone_arg(arg: ast.Arg) -> ast.Arg:
    return ast.Arg(span=arg.span, value=clone_expr(arg.value), name=arg.name)


def clone_stmt(stmt: ast.Stmt) -> ast.Stmt:
    if isinstance(stmt, ast.Assign):
        return ast.Assign(span=stmt.span, name=stmt.name, value=clone_expr(stmt.value))
    if isinstance(stmt, ast.Return):
        return ast.Return(span=stmt.span, value=clone_expr(stmt.value))
    if isinstance(stmt, ast.Hole):
        return ast.Hole(span=stmt.span, name=stmt.name)
    if isinstance(stmt, ast.If):
        else_block = None if stmt.else_block is None else clone_block(stmt.else_block)
        return ast.If(
            span=stmt.span,
            condition=clone_expr(stmt.condition),
            then_block=clone_block(stmt.then_block),
            else_block=else_block,
        )
    if isinstance(stmt, ast.While):
        return ast.While(span=stmt.span, condition=clone_expr(stmt.condition), body=clone_block(stmt.body))
    if isinstance(stmt, ast.For):
        return ast.For(
            span=stmt.span,
            name=stmt.name,
            iterable=clone_expr(stmt.iterable),
            body=clone_block(stmt.body),
        )
    if isinstance(stmt, ast.ErrorRegion):
        return ast.ErrorRegion(
            span=stmt.span,
            message=stmt.message,
            fragment=stmt.fragment,
            incomplete=stmt.incomplete,
        )
    raise TypeError(f"cannot clone statement {type(stmt)!r}")


def clone_block(block: ast.Block) -> ast.Block:
    return ast.Block(span=block.span, statements=[clone_stmt(stmt) for stmt in block.statements])


def clone_param(param: ast.Param) -> ast.Param:
    type_expr = None
    if param.type_expr is not None:
        type_expr = ast.TypeExpr(
            span=param.type_expr.span,
            name=param.type_expr.name,
            list_depth=param.type_expr.list_depth,
        )
    return ast.Param(span=param.span, name=param.name, type_expr=type_expr)


def clone_function(fn: ast.FunctionDef) -> ast.FunctionDef:
    return ast.FunctionDef(
        span=fn.span,
        name=fn.name,
        params=[clone_param(param) for param in fn.params],
        body=clone_block(fn.body),
        compact=fn.compact,
    )


def clone_record(record: ast.RecordDef) -> ast.RecordDef:
    fields = []
    for field in record.fields:
        fields.append(
            ast.Field(
                span=field.span,
                name=field.name,
                type_expr=ast.TypeExpr(
                    span=field.type_expr.span,
                    name=field.type_expr.name,
                    list_depth=field.type_expr.list_depth,
                ),
            )
        )
    return ast.RecordDef(span=record.span, name=record.name, fields=fields)
