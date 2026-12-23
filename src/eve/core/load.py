from __future__ import annotations

from dataclasses import dataclass, field

from eve.ast import nodes as ast
from eve.ast.clone import clone_function
from eve.core.graph import SemanticGraph
from eve.core.program import ResolvedProgram
from eve.core.resolve import resolve_graph
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.apply import apply_edit, register_function, register_record
from eve.operations.publish import (
    adopt_graph,
    confirm_graph,
    publish_structural,
    touched_from_edit,
)
from eve.operations.stamp import stamp_graph
from eve.operations.transaction import apply_edit_sequence
from eve.parser.parser import parse_source
from eve.types.infer import infer_program

LOAD_WORK = {
    "structural_passes": 0,
    "transaction_validations": 0,
    "prefix_replays": 0,
}

_EDIT_ITEMS = (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename, ast.Batch)


@dataclass
class _Snapshot:
    graph: SemanticGraph
    diagnostics: list[Diagnostic]
    index: int
    touched_functions: set[str] = field(default_factory=set)
    touched_records: set[str] = field(default_factory=set)


def load_source(source: str, filename: str = "<memory>") -> ResolvedProgram:
    LOAD_WORK["structural_passes"] = 0
    LOAD_WORK["transaction_validations"] = 0
    LOAD_WORK["prefix_replays"] = 0
    module = parse_source(source, filename=filename, complete=True)
    LOAD_WORK["structural_passes"] += 1
    return _load_module(module)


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


def _load_module(module: ast.Module) -> ResolvedProgram:
    graph = SemanticGraph(revision=1, parent=None)
    initial_lineage = graph.lineage_id
    initial_state = graph.state_id
    diagnostics = list(module.diagnostics)
    snapshots: list[_Snapshot] = []
    structural_failure: list[Diagnostic] | None = None
    last_resolved: ResolvedProgram | None = None

    for index, item in enumerate(module.items):
        item_diagnostics = _register_or_skip(graph, item)
        if item_diagnostics is not None:
            diagnostics.extend(item_diagnostics)
            continue
        if not isinstance(item, _EDIT_ITEMS):
            continue
        if structural_failure is not None:
            continue
        functions, records = touched_from_edit(graph, item)
        edit_diagnostics = _apply_structural_item(graph, item)
        if edit_diagnostics:
            diagnostics.extend(edit_diagnostics)
            structural_failure = list(edit_diagnostics)
            continue
        publish_structural(graph)
        snapshots.append(
            _Snapshot(
                graph=graph.copy(),
                diagnostics=list(diagnostics),
                index=index,
                touched_functions=functions,
                touched_records=records,
            )
        )

    last_valid: _Snapshot | None = None
    for snapshot in snapshots:
        LOAD_WORK["transaction_validations"] += 1
        completed = snapshot.graph.copy()
        completed_diagnostics = list(snapshot.diagnostics)
        _register_later_declarations(completed, module.items[snapshot.index + 1 :], completed_diagnostics)
        resolved, conflicts = confirm_graph(
            completed,
            module,
            completed_diagnostics,
            snapshot.touched_functions,
            snapshot.touched_records,
        )
        if conflicts:
            return _failed_load(module, initial_lineage, initial_state, last_valid, conflicts)
        last_valid = snapshot
        last_resolved = resolved

    if structural_failure is not None:
        return _failed_load(module, initial_lineage, initial_state, last_valid, structural_failure)

    if last_resolved is None:
        return analyze_graph(graph, module, diagnostics)
    return last_resolved


def _failed_load(
    module: ast.Module,
    lineage_id: str,
    state_id: str,
    last_valid: _Snapshot | None,
    conflicts: list[Diagnostic],
) -> ResolvedProgram:
    if last_valid is None:
        restored = SemanticGraph(
            revision=1,
            parent=None,
            lineage_id=lineage_id,
            state_id=state_id,
        )
        diagnostics = list(module.diagnostics)
        _register_later_declarations(restored, module.items, diagnostics)
    else:
        restored = last_valid.graph.copy()
        diagnostics = list(last_valid.diagnostics)
        _register_later_declarations(restored, module.items[last_valid.index + 1 :], diagnostics)
    failed = analyze_graph(restored, module, diagnostics + conflicts)
    failed.revision = restored.revision
    failed.failed_publication = True
    return failed


def _register_or_skip(
    graph: SemanticGraph,
    item: ast.Node,
) -> list[Diagnostic] | None:
    if isinstance(item, ast.ErrorRegion):
        return [Diagnostic(code="E01", message=item.message, span=item.span, incomplete=item.incomplete)]
    if isinstance(item, ast.FunctionDef):
        return register_function(graph, clone_function(item))
    if isinstance(item, ast.RecordDef):
        return register_record(graph, item)
    return None


def _register_later_declarations(
    graph: SemanticGraph,
    items: list[ast.Node],
    diagnostics: list[Diagnostic],
) -> None:
    for item in items:
        item_diagnostics = _register_or_skip(graph, item)
        if item_diagnostics:
            diagnostics.extend(item_diagnostics)


def _apply_structural_item(graph: SemanticGraph, item: ast.Edit | ast.Batch) -> list[Diagnostic]:
    candidate = graph.copy()
    if isinstance(item, ast.Batch):
        diagnostics = apply_edit_sequence(candidate, item.edits)
    else:
        diagnostics = apply_edit(candidate, item)
    if diagnostics:
        return diagnostics
    adopt_graph(graph, candidate)
    return []
