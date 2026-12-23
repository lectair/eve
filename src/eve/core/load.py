from __future__ import annotations

from eve.ast import nodes as ast
from eve.ast.clone import clone_function
from eve.core.graph import SemanticGraph
from eve.core.program import ResolvedProgram
from eve.core.resolve import resolve_graph
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.apply import apply_edit, register_function, register_record
from eve.operations.stamp import restamp_revision, stamp_graph
from eve.operations.transaction import apply_edit_sequence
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
            diagnostics.extend(register_record(graph, item))
            continue
        if isinstance(item, ast.Batch):
            if edit_failed:
                continue
            edit_diagnostics = _apply_published_batch(graph, item)
            diagnostics.extend(edit_diagnostics)
            if edit_diagnostics:
                edit_failed = True
            continue
        if isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename)):
            if edit_failed:
                continue
            edit_diagnostics = _apply_published_edit(graph, item)
            diagnostics.extend(edit_diagnostics)
            if edit_diagnostics:
                edit_failed = True

    stamp_graph(graph)
    program = analyze_graph(graph, module, diagnostics)
    return program


def apply_source(program: ResolvedProgram, text: str, filename: str = "<edit>") -> ResolvedProgram:
    from eve.operations.transaction import apply_isolated

    return apply_isolated(program, text, filename=filename)


def analyze_graph(
    graph: SemanticGraph,
    module: ast.Module,
    diagnostics: list[Diagnostic],
) -> ResolvedProgram:
    stamp_graph(graph)
    program = resolve_graph(graph, module, diagnostics)
    program.resolve_diagnostics = list(program.diagnostics)
    return infer_program(program)


def _apply_published_edit(graph: SemanticGraph, edit: ast.Edit) -> list[Diagnostic]:
    candidate = graph.copy()
    diagnostics = apply_edit(candidate, edit)
    if diagnostics:
        return diagnostics
    _adopt(graph, candidate)
    graph.parent = graph.revision
    graph.revision += 1
    restamp_revision(graph)
    return []


def _apply_published_batch(graph: SemanticGraph, batch: ast.Batch) -> list[Diagnostic]:
    candidate = graph.copy()
    diagnostics = apply_edit_sequence(candidate, batch.edits)
    if diagnostics:
        return diagnostics
    _adopt(graph, candidate)
    graph.parent = graph.revision
    graph.revision += 1
    restamp_revision(graph)
    return []


def _adopt(target: SemanticGraph, source: SemanticGraph) -> None:
    target.symbols = source.symbols
    target.functions = source.functions
    target.records = source.records
    target.record_ids = source.record_ids
    target.field_ids = source.field_ids
    target.holes = source.holes
    target.nodes = source.nodes
    target.edges = source.edges
    target.reverse = source.reverse
    target.next_id = source.next_id
    target.next_node = source.next_node
