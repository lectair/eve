from __future__ import annotations

from eve.ast import nodes as ast
from eve.ast.clone import clone_function, clone_record
from eve.core.graph import SemanticGraph
from eve.core.program import ResolvedProgram
from eve.core.resolve import resolve_graph
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.apply import apply_edit, register_function
from eve.parser.parser import parse_source
from eve.types.infer import infer_program


def load_source(source: str, filename: str = "<memory>") -> ResolvedProgram:
    module = parse_source(source, filename=filename, complete=True)
    graph = SemanticGraph(revision=1, parent=None)
    diagnostics = list(module.diagnostics)
    edit_failed = False

    for item in module.items:
        if isinstance(item, ast.ErrorRegion):
            diagnostics.append(
                Diagnostic(code="E01", message=item.message, span=item.span, incomplete=item.incomplete)
            )
            continue
        if isinstance(item, ast.FunctionDef):
            diagnostics.extend(register_function(graph, clone_function(item)))
            continue
        if isinstance(item, ast.RecordDef):
            if item.name in graph.records:
                diagnostics.append(
                    Diagnostic(
                        code="E02",
                        message=f"duplicate record {item.name}",
                        span=item.span,
                        target=item.name,
                    )
                )
            else:
                graph.records[item.name] = clone_record(item)
            continue
        if isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename, ast.Batch)):
            if edit_failed:
                continue
            edit_diagnostics = apply_edit(graph, item)
            diagnostics.extend(edit_diagnostics)
            if edit_diagnostics:
                edit_failed = True

    program = resolve_graph(graph, module, diagnostics)
    program.resolve_diagnostics = list(program.diagnostics)
    return infer_program(program)


def apply_source(program: ResolvedProgram, text: str, filename: str = "<edit>") -> ResolvedProgram:
    module = parse_source(text, filename=filename, complete=True)
    graph = program.graph.copy()
    graph.parent = program.revision
    diagnostics = list(module.diagnostics)
    for item in module.items:
        if isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename, ast.Batch)):
            diagnostics.extend(apply_edit(graph, item))
        elif isinstance(item, ast.ErrorRegion):
            diagnostics.append(Diagnostic(code="E01", message=item.message, span=item.span))
        else:
            diagnostics.append(
                Diagnostic(
                    code="E01",
                    message="apply_source accepts edit operations only",
                    span=getattr(item, "span", None),
                )
            )
    if diagnostics:
        failed = resolve_graph(program.graph, program.module, list(program.resolve_diagnostics) + diagnostics)
        failed.resolve_diagnostics = list(failed.diagnostics)
        failed = infer_program(failed)
        failed.revision = program.revision
        return failed
    resolved = resolve_graph(graph, program.module, [])
    resolved.resolve_diagnostics = list(resolved.diagnostics)
    return infer_program(resolved)
