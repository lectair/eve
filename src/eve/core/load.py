from __future__ import annotations

from eve.ast import nodes as ast
from eve.ast.clone import clone_function
from eve.core.graph import SemanticGraph
from eve.core.program import ResolvedProgram
from eve.core.resolve import resolve_graph
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.apply import apply_edit, register_function, register_record
from eve.operations.publish import publication_conflicts, touched_from_edit
from eve.operations.stamp import restamp_revision, stamp_graph
from eve.operations.transaction import apply_edit_sequence
from eve.parser.parser import parse_source
from eve.types.infer import infer_program


def load_source(source: str, filename: str = "<memory>") -> ResolvedProgram:
    module = parse_source(source, filename=filename, complete=True)
    edit_count = sum(
        1
        for item in module.items
        if isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename, ast.Batch))
    )
    program, conflicts = _load_module(module, edit_count)
    if not conflicts:
        return program
    for allowed in range(edit_count - 1, -1, -1):
        candidate, candidate_conflicts = _load_module(module, allowed)
        if not candidate_conflicts:
            failed = analyze_graph(
                candidate.graph,
                module,
                list(candidate.resolve_diagnostics) + conflicts,
            )
            failed.revision = candidate.revision
            return failed
    declared, _ignored = _load_module(module, 0)
    failed = analyze_graph(declared.graph, module, list(module.diagnostics) + conflicts)
    failed.revision = declared.revision
    return failed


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


def _load_module(module: ast.Module, allowed_edits: int) -> tuple[ResolvedProgram, list[Diagnostic]]:
    graph = SemanticGraph(revision=1, parent=None)
    diagnostics = list(module.diagnostics)
    edit_failed = False
    applied = 0
    touched_functions: set[str] = set()
    touched_records: set[str] = set()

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
            if edit_failed or applied >= allowed_edits:
                if applied >= allowed_edits:
                    edit_failed = True
                continue
            functions, records = touched_from_edit(graph, item)
            edit_diagnostics = _apply_published_batch(graph, item)
            diagnostics.extend(edit_diagnostics)
            applied += 1
            if edit_diagnostics:
                edit_failed = True
            else:
                touched_functions.update(functions)
                touched_records.update(records)
            continue
        if isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename)):
            if edit_failed or applied >= allowed_edits:
                if applied >= allowed_edits:
                    edit_failed = True
                continue
            functions, records = touched_from_edit(graph, item)
            edit_diagnostics = _apply_published_edit(graph, item)
            diagnostics.extend(edit_diagnostics)
            applied += 1
            if edit_diagnostics:
                edit_failed = True
            else:
                touched_functions.update(functions)
                touched_records.update(records)

    stamp_graph(graph)
    program = analyze_graph(graph, module, diagnostics)
    if applied == 0:
        return program, []
    conflicts = publication_conflicts(program, touched_functions, touched_records)
    return program, conflicts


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
    target.lineage_id = source.lineage_id
