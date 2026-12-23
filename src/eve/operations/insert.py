from __future__ import annotations

from eve.ast import nodes as ast
from eve.ast.clone import clone_stmt
from eve.core.graph import SemanticGraph
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.select import candidate_payload


def apply_insert(graph: SemanticGraph, edit: ast.Insert, register_holes) -> list[Diagnostic]:
    if edit.function not in graph.functions:
        return [
            Diagnostic(
                code="E18",
                message=f"edit target {edit.function} is not declared",
                span=edit.span,
                target=edit.function,
            )
        ]
    entity = graph.functions[edit.function]
    matches = _defining_assignments(entity.decl, edit.anchor)
    if not matches:
        return [
            Diagnostic(
                code="E16",
                message=f"no defining assignment of {edit.anchor} in {edit.function}",
                span=edit.span,
                target=f"{edit.function}.{edit.position}({edit.anchor})",
            )
        ]
    if len(matches) > 1:
        nodes = [item[2] for item in matches]
        return [
            Diagnostic(
                code="E17",
                message=f"{edit.function}.{edit.position}({edit.anchor}) is ambiguous",
                span=edit.span,
                target=f"{edit.function}.{edit.position}({edit.anchor})",
                data={
                    "count": len(matches),
                    "revision": graph.revision,
                    "candidates": candidate_payload(graph, nodes),
                },
            )
        ]
    statements, index, _assign = matches[0]
    insert_at = index if edit.position == "before" else index + 1
    if _unreachable_before(statements, insert_at):
        return [
            Diagnostic(
                code="E16",
                message=f"insertion in {edit.function} is unreachable",
                span=edit.span,
                target=f"{edit.function}.{edit.position}({edit.anchor})",
            )
        ]
    replacement = [clone_stmt(stmt) for stmt in edit.body.statements]
    statements[insert_at:insert_at] = replacement
    for stmt in replacement:
        register_holes(graph, entity, stmt)
    return []


def _defining_assignments(
    function: ast.FunctionDef, name: str
) -> list[tuple[list[ast.Stmt], int, ast.Assign]]:
    found: list[tuple[list[ast.Stmt], int, ast.Assign]] = []
    defined = {param.name for param in function.params}
    _walk_block(function.body.statements, name, defined, found)
    return found


def _walk_block(
    statements: list[ast.Stmt],
    name: str,
    defined: set[str],
    found: list[tuple[list[ast.Stmt], int, ast.Assign]],
) -> set[str]:
    current = set(defined)
    for index, stmt in enumerate(statements):
        if isinstance(stmt, ast.Assign):
            if stmt.name == name and stmt.name not in current:
                found.append((statements, index, stmt))
            current.add(stmt.name)
        elif isinstance(stmt, ast.If):
            then_defined = _walk_block(stmt.then_block.statements, name, set(current), found)
            if stmt.else_block is None:
                else_defined = set(current)
            else:
                else_defined = _walk_block(stmt.else_block.statements, name, set(current), found)
            current = then_defined & else_defined
        elif isinstance(stmt, ast.While):
            _walk_block(stmt.body.statements, name, set(current), found)
        elif isinstance(stmt, ast.For):
            body_defined = set(current)
            body_defined.add(stmt.name)
            _walk_block(stmt.body.statements, name, body_defined, found)
    return current


def _unreachable_before(statements: list[ast.Stmt], index: int) -> bool:
    for stmt in statements[:index]:
        if _always_returns(stmt):
            return True
    return False


def _always_returns(stmt: ast.Stmt) -> bool:
    if isinstance(stmt, ast.Return):
        return True
    if isinstance(stmt, ast.If) and stmt.else_block is not None:
        return _block_returns(stmt.then_block.statements) and _block_returns(stmt.else_block.statements)
    return False


def _block_returns(statements: list[ast.Stmt]) -> bool:
    for stmt in statements:
        if _always_returns(stmt):
            return True
    return False
