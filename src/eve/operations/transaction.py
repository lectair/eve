from __future__ import annotations

from dataclasses import dataclass, field

from eve.ast import nodes as ast
from eve.core.graph import SemanticGraph
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.apply import apply_edit, apply_node_replace
from eve.operations.stamp import restamp_revision, stamp_graph
from eve.parser.parser import parse_source


@dataclass
class Candidate:
    base_revision: int
    graph: SemanticGraph
    diagnostics: list[Diagnostic] = field(default_factory=list)
    failed: bool = False


def begin_candidate(program: ResolvedProgram, base: int | None = None) -> Candidate:
    if program.graph is None:
        raise ValueError("program has no semantic graph")
    if base is not None and base != program.revision:
        candidate = Candidate(base_revision=program.revision or 0, graph=program.graph.copy(), failed=True)
        candidate.diagnostics.append(
            Diagnostic(
                code="E16",
                message=f"stale base revision {base}",
                target=str(base),
                data={"revision": program.revision, "requested": base},
            )
        )
        return candidate
    graph = program.graph.copy()
    stamp_graph(graph)
    return Candidate(base_revision=program.revision or graph.revision, graph=graph)


def apply_candidate_edit(candidate: Candidate, edit: ast.Edit | ast.Batch) -> list[Diagnostic]:
    if candidate.failed:
        return list(candidate.diagnostics)
    if isinstance(edit, ast.Batch):
        diagnostics = apply_edit_sequence(candidate.graph, edit.edits)
    else:
        diagnostics = apply_edit(candidate.graph, edit)
    if diagnostics:
        candidate.failed = True
        candidate.diagnostics.extend(diagnostics)
    return diagnostics


def apply_candidate_text(candidate: Candidate, text: str, filename: str = "<edit>") -> list[Diagnostic]:
    module = parse_source(text, filename=filename, complete=True)
    diagnostics = list(module.diagnostics)
    if diagnostics:
        candidate.failed = True
        candidate.diagnostics.extend(diagnostics)
        return diagnostics
    for item in module.items:
        if isinstance(item, ast.Batch):
            item_diagnostics = apply_edit_sequence(candidate.graph, item.edits)
        elif isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename)):
            item_diagnostics = apply_edit(candidate.graph, item)
        elif isinstance(item, ast.ErrorRegion):
            item_diagnostics = [Diagnostic(code="E01", message=item.message, span=item.span)]
        else:
            item_diagnostics = [
                Diagnostic(
                    code="E01",
                    message="transactions accept edit operations only",
                    span=getattr(item, "span", None),
                )
            ]
        if item_diagnostics:
            candidate.failed = True
            candidate.diagnostics.extend(item_diagnostics)
            return item_diagnostics
    return []


def apply_candidate_node(
    candidate: Candidate,
    node_id: str,
    revision: int,
    value: ast.Expr,
) -> list[Diagnostic]:
    if candidate.failed:
        return list(candidate.diagnostics)
    diagnostics = apply_node_replace(candidate.graph, node_id, revision, value)
    if diagnostics:
        candidate.failed = True
        candidate.diagnostics.extend(diagnostics)
    return diagnostics


def apply_edit_sequence(graph: SemanticGraph, edits: list[ast.Edit]) -> list[Diagnostic]:
    working = graph.copy()
    for edit in edits:
        diagnostics = apply_edit(working, edit)
        if diagnostics:
            return diagnostics
    _publish_into(graph, working)
    return []


def commit_candidate(program: ResolvedProgram, candidate: Candidate) -> tuple[ResolvedProgram, list[Diagnostic]]:
    from eve.core.load import analyze_graph

    if candidate.failed:
        failed = _failed_program(program, candidate.diagnostics)
        return failed, list(candidate.diagnostics)
    published = candidate.graph
    published.parent = candidate.base_revision
    published.revision = (program.revision or candidate.base_revision) + 1
    restamp_revision(published)
    resolved = analyze_graph(published, program.module, [])
    return resolved, []


def apply_isolated(program: ResolvedProgram, edits_text: str, filename: str = "<edit>") -> ResolvedProgram:
    candidate = begin_candidate(program)
    apply_candidate_text(candidate, edits_text, filename=filename)
    resolved, _diagnostics = commit_candidate(program, candidate)
    return resolved


def _publish_into(target: SemanticGraph, source: SemanticGraph) -> None:
    target.revision = source.revision
    target.parent = source.parent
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


def _failed_program(program: ResolvedProgram, diagnostics: list[Diagnostic]) -> ResolvedProgram:
    from eve.core.load import analyze_graph

    failed = analyze_graph(program.graph, program.module, list(program.resolve_diagnostics) + diagnostics)
    failed.revision = program.revision
    return failed
