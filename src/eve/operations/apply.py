from __future__ import annotations

from eve.ast import nodes as ast
from eve.ast.clone import clone_expr, clone_stmt
from eve.core.graph import FunctionEntity, HoleEntity, SemanticGraph, Symbol
from eve.diagnostics.diagnostic import Diagnostic


def apply_edits(graph: SemanticGraph, edits: list[ast.Edit | ast.Batch]) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for edit in edits:
        diagnostics.extend(apply_edit(graph, edit))
        if diagnostics:
            return diagnostics
    return diagnostics


def apply_edit(graph: SemanticGraph, edit: ast.Edit | ast.Batch) -> list[Diagnostic]:
    if isinstance(edit, ast.Batch):
        return [
            Diagnostic(
                code="E14",
                message="begin/commit batches are not part of milestone 3",
                span=edit.span,
            )
        ]
    if isinstance(edit, ast.Resolve):
        return _apply_resolve(graph, edit)
    if isinstance(edit, ast.Replace):
        return _apply_replace(graph, edit)
    return [
        Diagnostic(
            code="E14",
            message=f"{edit.kind} is parsed but not applied in milestone 3",
            span=edit.span,
        )
    ]


def _apply_resolve(graph: SemanticGraph, edit: ast.Resolve) -> list[Diagnostic]:
    matches = [
        hole
        for hole in graph.holes.values()
        if hole.name == edit.name and not hole.resolved
    ]
    if not matches:
        return [
            Diagnostic(
                code="E15",
                message=f"unknown or already resolved hole {edit.name}",
                span=edit.span,
                target=edit.name,
            )
        ]
    if len(matches) > 1:
        return [
            Diagnostic(
                code="E17",
                message=f"ambiguous hole {edit.name}",
                span=edit.span,
                target=edit.name,
                data={"candidates": [hole.owner for hole in matches]},
            )
        ]
    hole = matches[0]
    function = graph.functions[hole.owner]
    if edit.value is not None:
        return [
            Diagnostic(
                code="E19",
                message=f"block hole {edit.name} must be resolved with a statement block",
                span=edit.span,
                target=edit.name,
            )
        ]
    if edit.body is None:
        return [
            Diagnostic(
                code="E15",
                message=f"resolve {edit.name} has no replacement",
                span=edit.span,
                target=edit.name,
            )
        ]
    replacement = [clone_stmt(stmt) for stmt in edit.body.statements]
    if not _replace_hole(function.decl.body.statements, edit.name, replacement):
        return [
            Diagnostic(
                code="E15",
                message=f"hole {edit.name} is no longer present",
                span=edit.span,
                target=edit.name,
            )
        ]
    hole.resolved = True
    function.hole_ids.pop(edit.name, None)
    for stmt in replacement:
        _register_holes(graph, function, stmt)
    graph.revision += 1
    return []


def _apply_replace(graph: SemanticGraph, edit: ast.Replace) -> list[Diagnostic]:
    target = edit.target
    if target.function not in graph.functions:
        return [
            Diagnostic(
                code="E18",
                message=f"edit target {target.function} is not declared",
                span=edit.span,
                target=target.function,
            )
        ]
    if target.arg_index is not None or target.arg_name is not None:
        return [
            Diagnostic(
                code="E14",
                message="argument-level replace is not part of milestone 3",
                span=edit.span,
                target=f"{target.function}.{target.selector}",
            )
        ]
    function = graph.functions[target.function]
    if target.selector == "return":
        returns = _collect_returns(function.decl)
        if len(returns) != 1:
            return [
                Diagnostic(
                    code="E17" if returns else "E16",
                    message=(
                        f"{target.function}.return is ambiguous"
                        if returns
                        else f"{target.function} has no return to replace"
                    ),
                    span=edit.span,
                    target=f"{target.function}.return",
                    data={"count": len(returns)},
                )
            ]
        returns[0].value = clone_expr(edit.value)
        graph.revision += 1
        return []

    calls = _collect_calls(function.decl, target.selector)
    methods = _collect_methods(function.decl, target.selector)
    matches = len(calls) + len(methods)
    if matches != 1:
        return [
            Diagnostic(
                code="E17" if matches else "E16",
                message=(
                    f"{target.function}.{target.selector} is ambiguous"
                    if matches
                    else f"no unique {target.selector} in {target.function}"
                ),
                span=edit.span,
                target=f"{target.function}.{target.selector}",
                data={"count": matches},
            )
        ]
    replacement = clone_expr(edit.value)
    if calls:
        if not isinstance(replacement, ast.Call):
            return [
                Diagnostic(
                    code="E16",
                    message="replacing a call requires a call expression",
                    span=edit.span,
                    target=f"{target.function}.{target.selector}",
                )
            ]
        current = calls[0]
        current.callee = replacement.callee
        current.args = replacement.args
        current.callee_kind = replacement.callee_kind
        current.resolved = None
    else:
        if not isinstance(replacement, ast.Call):
            return [
                Diagnostic(
                    code="E16",
                    message="replacing a method requires a call expression",
                    span=edit.span,
                    target=f"{target.function}.{target.selector}",
                )
            ]
        current = methods[0]
        current.name = replacement.callee
        current.args = replacement.args
    graph.revision += 1
    return []


def register_function(graph: SemanticGraph, decl: ast.FunctionDef) -> list[Diagnostic]:
    if decl.name in graph.functions:
        return [
            Diagnostic(
                code="E02",
                message=f"duplicate function {decl.name}",
                span=decl.span,
                target=decl.name,
            )
        ]
    symbol_id = graph.alloc("fn")
    entity = FunctionEntity(symbol_id=symbol_id, name=decl.name, decl=decl)
    graph.functions[decl.name] = entity
    graph.symbols[symbol_id] = Symbol(
        symbol_id=symbol_id,
        name=decl.name,
        kind="function",
        owner=None,
        span=decl.span,
    )
    graph.nodes[symbol_id] = GraphNode_function(symbol_id, decl)
    for stmt in decl.body.statements:
        _register_holes(graph, entity, stmt)
    return []


def GraphNode_function(symbol_id: str, decl: ast.FunctionDef):
    from eve.core.graph import GraphNode

    return GraphNode(node_id=symbol_id, kind="function", owner=None, span=decl.span)


def _register_holes(graph: SemanticGraph, entity: FunctionEntity, stmt: ast.Stmt) -> None:
    if isinstance(stmt, ast.Hole):
        hole_id = graph.alloc("hole")
        entity.hole_ids[stmt.name] = hole_id
        graph.holes[hole_id] = HoleEntity(
            symbol_id=hole_id,
            name=stmt.name,
            owner=entity.name,
            span=stmt.span,
        )
        graph.symbols[hole_id] = Symbol(
            symbol_id=hole_id,
            name=stmt.name,
            kind="hole",
            owner=entity.name,
            span=stmt.span,
        )
        graph.add_edge(entity.symbol_id, hole_id, "contains")
        return
    if isinstance(stmt, ast.If):
        for inner in stmt.then_block.statements:
            _register_holes(graph, entity, inner)
        if stmt.else_block is not None:
            for inner in stmt.else_block.statements:
                _register_holes(graph, entity, inner)
    if isinstance(stmt, ast.While):
        for inner in stmt.body.statements:
            _register_holes(graph, entity, inner)
    if isinstance(stmt, ast.For):
        for inner in stmt.body.statements:
            _register_holes(graph, entity, inner)


def _collect_returns(fn: ast.FunctionDef) -> list[ast.Return]:
    found: list[ast.Return] = []
    _walk_returns(fn.body.statements, found)
    return found


def _walk_returns(statements: list[ast.Stmt], found: list[ast.Return]) -> None:
    for stmt in statements:
        if isinstance(stmt, ast.Return):
            found.append(stmt)
        elif isinstance(stmt, ast.If):
            _walk_returns(stmt.then_block.statements, found)
            if stmt.else_block is not None:
                _walk_returns(stmt.else_block.statements, found)
        elif isinstance(stmt, ast.While):
            _walk_returns(stmt.body.statements, found)
        elif isinstance(stmt, ast.For):
            _walk_returns(stmt.body.statements, found)


def _replace_hole(statements: list[ast.Stmt], name: str, replacement: list[ast.Stmt]) -> bool:
    for index, stmt in enumerate(statements):
        if isinstance(stmt, ast.Hole) and stmt.name == name:
            statements[index : index + 1] = replacement
            return True
        if isinstance(stmt, ast.If):
            if _replace_hole(stmt.then_block.statements, name, replacement):
                return True
            if stmt.else_block is not None and _replace_hole(stmt.else_block.statements, name, replacement):
                return True
        if isinstance(stmt, ast.While) and _replace_hole(stmt.body.statements, name, replacement):
            return True
        if isinstance(stmt, ast.For) and _replace_hole(stmt.body.statements, name, replacement):
            return True
    return False


def _collect_methods(fn: ast.FunctionDef, name: str) -> list[ast.MethodCall]:
    found: list[ast.MethodCall] = []
    for stmt in fn.body.statements:
        _walk_methods_stmt(stmt, name, found)
    return found


def _walk_methods_stmt(stmt: ast.Stmt, name: str, found: list[ast.MethodCall]) -> None:
    if isinstance(stmt, ast.Assign):
        _walk_methods_expr(stmt.value, name, found)
    elif isinstance(stmt, ast.Return):
        _walk_methods_expr(stmt.value, name, found)
    elif isinstance(stmt, ast.If):
        _walk_methods_expr(stmt.condition, name, found)
        for inner in stmt.then_block.statements:
            _walk_methods_stmt(inner, name, found)
        if stmt.else_block is not None:
            for inner in stmt.else_block.statements:
                _walk_methods_stmt(inner, name, found)
    elif isinstance(stmt, ast.While):
        _walk_methods_expr(stmt.condition, name, found)
        for inner in stmt.body.statements:
            _walk_methods_stmt(inner, name, found)
    elif isinstance(stmt, ast.For):
        _walk_methods_expr(stmt.iterable, name, found)
        for inner in stmt.body.statements:
            _walk_methods_stmt(inner, name, found)


def _walk_methods_expr(expr: ast.Expr, name: str, found: list[ast.MethodCall]) -> None:
    if isinstance(expr, ast.MethodCall):
        if expr.name == name and expr.args is not None:
            found.append(expr)
        _walk_methods_expr(expr.receiver, name, found)
        if expr.args:
            for arg in expr.args:
                _walk_methods_expr(arg.value, name, found)
        return
    if isinstance(expr, ast.Unary):
        _walk_methods_expr(expr.operand, name, found)
    elif isinstance(expr, ast.Binary):
        _walk_methods_expr(expr.left, name, found)
        _walk_methods_expr(expr.right, name, found)
    elif isinstance(expr, ast.Call):
        for arg in expr.args:
            _walk_methods_expr(arg.value, name, found)
    elif isinstance(expr, ast.Index):
        _walk_methods_expr(expr.receiver, name, found)
        _walk_methods_expr(expr.index, name, found)
    elif isinstance(expr, ast.ListLit):
        for item in expr.elements:
            _walk_methods_expr(item, name, found)


def _collect_calls(fn: ast.FunctionDef, name: str) -> list[ast.Call]:
    found: list[ast.Call] = []
    for stmt in fn.body.statements:
        _walk_calls_stmt(stmt, name, found)
    return found


def _walk_calls_stmt(stmt: ast.Stmt, name: str, found: list[ast.Call]) -> None:
    if isinstance(stmt, ast.Assign):
        _walk_calls_expr(stmt.value, name, found)
    elif isinstance(stmt, ast.Return):
        _walk_calls_expr(stmt.value, name, found)
    elif isinstance(stmt, ast.If):
        _walk_calls_expr(stmt.condition, name, found)
        for inner in stmt.then_block.statements:
            _walk_calls_stmt(inner, name, found)
        if stmt.else_block is not None:
            for inner in stmt.else_block.statements:
                _walk_calls_stmt(inner, name, found)
    elif isinstance(stmt, ast.While):
        _walk_calls_expr(stmt.condition, name, found)
        for inner in stmt.body.statements:
            _walk_calls_stmt(inner, name, found)
    elif isinstance(stmt, ast.For):
        _walk_calls_expr(stmt.iterable, name, found)
        for inner in stmt.body.statements:
            _walk_calls_stmt(inner, name, found)


def _walk_calls_expr(expr: ast.Expr, name: str, found: list[ast.Call]) -> None:
    if isinstance(expr, ast.Call) and expr.callee == name:
        found.append(expr)
        for arg in expr.args:
            _walk_calls_expr(arg.value, name, found)
        return
    if isinstance(expr, ast.Unary):
        _walk_calls_expr(expr.operand, name, found)
    elif isinstance(expr, ast.Binary):
        _walk_calls_expr(expr.left, name, found)
        _walk_calls_expr(expr.right, name, found)
    elif isinstance(expr, ast.Call):
        for arg in expr.args:
            _walk_calls_expr(arg.value, name, found)
    elif isinstance(expr, ast.MethodCall):
        _walk_calls_expr(expr.receiver, name, found)
        if expr.args:
            for arg in expr.args:
                _walk_calls_expr(arg.value, name, found)
    elif isinstance(expr, ast.Index):
        _walk_calls_expr(expr.receiver, name, found)
        _walk_calls_expr(expr.index, name, found)
    elif isinstance(expr, ast.ListLit):
        for item in expr.elements:
            _walk_calls_expr(item, name, found)
