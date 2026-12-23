from __future__ import annotations

from dataclasses import dataclass, field

from eve.ast import nodes as ast
from eve.core.graph import SemanticGraph
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.apply import apply_edit, apply_node_replace
from eve.operations.publish import (
    confirm_graph,
    consumed_candidate_diagnostic,
    foreign_candidate_diagnostic,
    publish_structural,
    reject_publication,
    stale_base_diagnostic,
    touched_from_edit,
)
from eve.operations.stamp import stamp_graph
from eve.parser.parser import parse_source


@dataclass
class Candidate:
    lineage_id: str
    base_revision: int
    graph: SemanticGraph
    diagnostics: list[Diagnostic] = field(default_factory=list)
    failed: bool = False
    status: str = "open"
    touched_functions: set[str] = field(default_factory=set)
    touched_records: set[str] = field(default_factory=set)
    base_state_id: str = ""


def begin_candidate(program: ResolvedProgram, base: int | None = None) -> Candidate:
    if program.graph is None:
        raise ValueError("program has no semantic graph")
    lineage = program.graph.lineage_id
    state_id = program.graph.state_id
    if base is not None and base != program.revision:
        candidate = Candidate(
            lineage_id=lineage,
            base_revision=program.revision or 0,
            graph=program.graph.copy(),
            failed=True,
            status="failed",
            base_state_id=state_id,
        )
        candidate.diagnostics.append(
            stale_base_diagnostic(program.revision, base, state_id, state_id)
        )
        return candidate
    graph = program.graph.copy()
    stamp_graph(graph)
    return Candidate(
        lineage_id=lineage,
        base_revision=program.revision or graph.revision,
        graph=graph,
        base_state_id=state_id,
    )


def apply_candidate_edit(candidate: Candidate, edit: ast.Edit | ast.Batch) -> list[Diagnostic]:
    blocked = _blocked(candidate)
    if blocked:
        return blocked
    functions, records = touched_from_edit(candidate.graph, edit)
    if isinstance(edit, ast.Batch):
        diagnostics = apply_edit_sequence(candidate.graph, edit.edits)
    else:
        diagnostics = apply_edit(candidate.graph, edit)
    if diagnostics:
        _fail(candidate, diagnostics)
        return diagnostics
    candidate.touched_functions.update(functions)
    candidate.touched_records.update(records)
    return []


def apply_candidate_text(candidate: Candidate, text: str, filename: str = "<edit>") -> list[Diagnostic]:
    blocked = _blocked(candidate)
    if blocked:
        return blocked
    module = parse_source(text, filename=filename, complete=True)
    diagnostics = list(module.diagnostics)
    if diagnostics:
        _fail(candidate, diagnostics)
        return diagnostics
    for item in module.items:
        if isinstance(item, ast.Batch):
            functions, records = touched_from_edit(candidate.graph, item)
            item_diagnostics = apply_edit_sequence(candidate.graph, item.edits)
        elif isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename)):
            functions, records = touched_from_edit(candidate.graph, item)
            item_diagnostics = apply_edit(candidate.graph, item)
        elif isinstance(item, ast.ErrorRegion):
            functions, records = set(), set()
            item_diagnostics = [Diagnostic(code="E01", message=item.message, span=item.span)]
        else:
            functions, records = set(), set()
            item_diagnostics = [
                Diagnostic(
                    code="E01",
                    message="transactions accept edit operations only",
                    span=getattr(item, "span", None),
                )
            ]
        if item_diagnostics:
            _fail(candidate, item_diagnostics)
            return item_diagnostics
        candidate.touched_functions.update(functions)
        candidate.touched_records.update(records)
    return []


def apply_candidate_node(
    candidate: Candidate,
    node_id: str,
    revision: int,
    value: ast.Expr,
) -> list[Diagnostic]:
    blocked = _blocked(candidate)
    if blocked:
        return blocked
    diagnostics = apply_node_replace(candidate.graph, node_id, revision, value)
    if diagnostics:
        _fail(candidate, diagnostics)
        return diagnostics
    owner = None
    node = candidate.graph.nodes.get(node_id)
    if node is not None:
        owner = node.owner
    if owner:
        candidate.touched_functions.add(owner)
    return []


def apply_edit_sequence(graph: SemanticGraph, edits: list[ast.Edit]) -> list[Diagnostic]:
    working = graph.copy()
    for edit in edits:
        diagnostics = apply_edit(working, edit)
        if diagnostics:
            return diagnostics
    _publish_into(graph, working)
    return []


def commit_candidate(program: ResolvedProgram, candidate: Candidate) -> tuple[ResolvedProgram, list[Diagnostic]]:
    if program.graph is None:
        raise ValueError("program has no semantic graph")
    if candidate.status == "committed":
        diagnostics = [consumed_candidate_diagnostic("committed")]
        return reject_publication(program, diagnostics), diagnostics
    if candidate.status in {"failed", "stale", "abandoned"} or candidate.failed:
        diagnostics = list(candidate.diagnostics) or [consumed_candidate_diagnostic(candidate.status)]
        return reject_publication(program, diagnostics), diagnostics
    if candidate.lineage_id != program.graph.lineage_id:
        diagnostics = [foreign_candidate_diagnostic(program.graph.lineage_id, candidate.lineage_id)]
        candidate.status = "stale"
        candidate.failed = True
        candidate.diagnostics.extend(diagnostics)
        return reject_publication(program, diagnostics), diagnostics
    if (
        candidate.base_revision != program.revision
        or candidate.base_state_id != program.graph.state_id
    ):
        diagnostics = [
            stale_base_diagnostic(
                program.revision,
                candidate.base_revision,
                program.graph.state_id,
                candidate.base_state_id,
            )
        ]
        candidate.status = "stale"
        candidate.failed = True
        candidate.diagnostics.extend(diagnostics)
        return reject_publication(program, diagnostics), diagnostics

    published = candidate.graph.copy()
    published.revision = candidate.base_revision
    published.state_id = candidate.base_state_id
    publish_structural(published)
    resolved, conflicts = confirm_graph(
        published,
        program.module,
        [],
        candidate.touched_functions,
        candidate.touched_records,
    )
    if conflicts:
        candidate.status = "failed"
        candidate.failed = True
        candidate.diagnostics.extend(conflicts)
        return reject_publication(program, conflicts), conflicts
    candidate.status = "committed"
    return resolved, []


def abandon_candidate(candidate: Candidate) -> None:
    if candidate.status == "open":
        candidate.status = "abandoned"
        candidate.failed = True


def apply_isolated(program: ResolvedProgram, edits_text: str, filename: str = "<edit>") -> ResolvedProgram:
    module = parse_source(edits_text, filename=filename, complete=True)
    if module.diagnostics:
        return reject_publication(program, list(module.diagnostics))
    current = program
    for item in module.items:
        if isinstance(item, ast.Batch):
            current = _commit_isolated_item(current, item)
        elif isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename)):
            current = _commit_isolated_item(current, item)
        elif isinstance(item, ast.ErrorRegion):
            return reject_publication(
                current,
                [Diagnostic(code="E01", message=item.message, span=item.span)],
            )
        else:
            return reject_publication(
                current,
                [
                    Diagnostic(
                        code="E01",
                        message="transactions accept edit operations only",
                        span=getattr(item, "span", None),
                    )
                ],
            )
        if current.failed_publication:
            return current
    return current


def _commit_isolated_item(
    program: ResolvedProgram,
    item: ast.Edit | ast.Batch,
) -> ResolvedProgram:
    candidate = begin_candidate(program)
    apply_candidate_edit(candidate, item)
    resolved, _diagnostics = commit_candidate(program, candidate)
    return resolved


def _blocked(candidate: Candidate) -> list[Diagnostic]:
    if candidate.status != "open" or candidate.failed:
        diagnostics = list(candidate.diagnostics) or [consumed_candidate_diagnostic(candidate.status)]
        return diagnostics
    return []


def _fail(candidate: Candidate, diagnostics: list[Diagnostic]) -> None:
    candidate.failed = True
    candidate.status = "failed"
    candidate.diagnostics.extend(diagnostics)


def _publish_into(target: SemanticGraph, source: SemanticGraph) -> None:
    from eve.operations.publish import adopt_graph

    adopt_graph(target, source)
