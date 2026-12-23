from __future__ import annotations

from eve.ast import nodes as ast
from eve.ast.clone import clone_expr
from eve.core.graph import SemanticGraph
from eve.diagnostics.diagnostic import Diagnostic


def apply_argument_replace(
    graph: SemanticGraph,
    target: ast.EditTarget,
    value: ast.Expr,
    match: ast.Call | ast.MethodCall,
    span,
) -> list[Diagnostic]:
    args = match.args if isinstance(match, ast.Call) else match.args
    if args is None:
        return [
            Diagnostic(
                code="E16",
                message="selected target has no arguments",
                span=span,
                target=f"{target.function}.{target.selector}",
            )
        ]
    names = _parameter_names(graph, match)
    if target.arg_index is not None:
        if target.arg_index < 0 or target.arg_index >= len(args):
            return [
                Diagnostic(
                    code="E16",
                    message=f"argument index {target.arg_index} does not exist",
                    span=span,
                    target=f"{target.function}.{target.selector}.args[{target.arg_index}]",
                )
            ]
        args[target.arg_index].value = clone_expr(value)
        return []

    assert target.arg_name is not None
    if names is None or target.arg_name not in names:
        return [
            Diagnostic(
                code="E16",
                message=f"signature does not accept argument {target.arg_name}",
                span=span,
                target=f"{target.function}.{target.selector}.args.{target.arg_name}",
            )
        ]
    bound = _bound_argument(args, names, target.arg_name)
    if bound is not None:
        bound.value = clone_expr(value)
        return []
    args.append(ast.Arg(span=span, value=clone_expr(value), name=target.arg_name))
    return []


def _parameter_names(graph: SemanticGraph, match: ast.Call | ast.MethodCall) -> list[str] | None:
    if isinstance(match, ast.MethodCall):
        # Collection methods have no source-level parameter names in v0.1.
        return None
    if match.callee_kind == "record":
        record = graph.records.get(match.callee)
        if record is None:
            return None
        return [field.name for field in record.fields]
    function = graph.functions.get(match.callee)
    if function is None:
        return None
    return [param.name for param in function.decl.params]


def _bound_argument(args: list[ast.Arg], names: list[str], wanted: str) -> ast.Arg | None:
    positional_index = 0
    for arg in args:
        if arg.name is None:
            if positional_index < len(names) and names[positional_index] == wanted:
                return arg
            positional_index += 1
            continue
        if arg.name == wanted:
            return arg
    return None
