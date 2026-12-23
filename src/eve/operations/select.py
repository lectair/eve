from __future__ import annotations

from eve.ast import nodes as ast
from eve.core.graph import SemanticGraph
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.walk import iter_function_exprs


def collect_returns(fn: ast.FunctionDef) -> list[ast.Return]:
    found: list[ast.Return] = []
    _walk_returns(fn.body.statements, found)
    return found


def collect_calls(fn: ast.FunctionDef, name: str) -> list[ast.Call]:
    return [expr for expr in iter_function_exprs(fn) if isinstance(expr, ast.Call) and expr.callee == name]


def collect_methods(fn: ast.FunctionDef, name: str) -> list[ast.MethodCall]:
    return [
        expr
        for expr in iter_function_exprs(fn)
        if isinstance(expr, ast.MethodCall) and expr.name == name and expr.args is not None
    ]


def select_replace_target(
    graph: SemanticGraph,
    function_name: str,
    selector: str,
    span,
) -> tuple[ast.Return | ast.Call | ast.MethodCall | None, list[Diagnostic]]:
    function = graph.functions[function_name].decl
    if selector == "return":
        returns = collect_returns(function)
        if len(returns) != 1:
            return None, [
                _ambiguous_or_missing(
                    graph,
                    function_name,
                    selector,
                    returns,
                    span,
                    missing=f"{function_name} has no return to replace",
                    ambiguous=f"{function_name}.return is ambiguous",
                )
            ]
        return returns[0], []

    calls = collect_calls(function, selector)
    methods = collect_methods(function, selector)
    matches: list[ast.Call | ast.MethodCall] = [*calls, *methods]
    if len(matches) != 1:
        return None, [
            _ambiguous_or_missing(
                graph,
                function_name,
                selector,
                matches,
                span,
                missing=f"no unique {selector} in {function_name}",
                ambiguous=f"{function_name}.{selector} is ambiguous",
            )
        ]
    return matches[0], []


def candidate_payload(graph: SemanticGraph, nodes: list[ast.Node]) -> list[dict]:
    payload = []
    for node in nodes:
        payload.append(
            {
                "node_id": node.node_id,
                "revision": graph.revision,
                "kind": node.kind,
                "span": None if node.span is None else node.span.to_dict(),
            }
        )
    return payload


def _ambiguous_or_missing(
    graph: SemanticGraph,
    function_name: str,
    selector: str,
    matches: list,
    span,
    missing: str,
    ambiguous: str,
) -> Diagnostic:
    return Diagnostic(
        code="E17" if matches else "E16",
        message=ambiguous if matches else missing,
        span=span,
        target=f"{function_name}.{selector}",
        data={
            "count": len(matches),
            "revision": graph.revision,
            "candidates": candidate_payload(graph, matches),
        },
    )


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
