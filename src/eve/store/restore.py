from __future__ import annotations

from uuid import uuid4

from eve.ast.nodes import Module
from eve.core.graph import SemanticGraph
from eve.core.load import analyze_graph
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.stamp import restamp_revision
from eve.store.codec import dumps_diagnostics, dumps_graph, loads_diagnostics, loads_graph


def snapshot_loaded_program(program: ResolvedProgram) -> tuple[SemanticGraph, list[Diagnostic], bool]:
    if program.graph is None:
        raise ValueError("program has no semantic graph")
    graph = program.graph.copy()
    if program.failed_publication:
        return graph, list(program.diagnostics), True
    return graph, _regenerable_diagnostics(program.diagnostics), False


def adopt_session_graph(graph: SemanticGraph) -> SemanticGraph:
    adopted = graph.copy()
    adopted.revision = 1
    adopted.parent = None
    adopted.parent_state_id = None
    adopted.state_id = uuid4().hex
    restamp_revision(adopted)
    return adopted


def restore_program(
    graph_json: str,
    diagnostics_json: str,
    filename: str,
    source: str,
    failed_publication: bool = False,
) -> ResolvedProgram:
    graph = loads_graph(graph_json)
    persisted = loads_diagnostics(diagnostics_json)
    parse_diagnostics = _regenerable_diagnostics(persisted)
    module = Module(filename=filename, source=source, items=[], diagnostics=[])
    program = analyze_graph(graph, module, parse_diagnostics)
    program.failed_publication = failed_publication
    if failed_publication:
        program.diagnostics = _merge_diagnostics(program.diagnostics, persisted)
        program.resolve_diagnostics = list(program.diagnostics)
    return program


def persist_program(program: ResolvedProgram) -> tuple[str, str]:
    if program.graph is None:
        raise ValueError("program has no semantic graph")
    if program.failed_publication:
        diagnostics = list(program.diagnostics)
    else:
        diagnostics = _regenerable_diagnostics(program.diagnostics)
    return dumps_graph(program.graph), dumps_diagnostics(diagnostics)


def persist_program_graph(graph: SemanticGraph, diagnostics: list[Diagnostic]) -> tuple[str, str]:
    return dumps_graph(graph), dumps_diagnostics(diagnostics)


def _regenerable_diagnostics(diagnostics: list[Diagnostic]) -> list[Diagnostic]:
    return [
        diagnostic
        for diagnostic in diagnostics
        if diagnostic.owner is None and diagnostic.code in {"E01", "E02"}
    ]


def _merge_diagnostics(current: list[Diagnostic], persisted: list[Diagnostic]) -> list[Diagnostic]:
    merged = list(current)
    seen = {_diagnostic_key(item) for item in merged}
    for diagnostic in persisted:
        key = _diagnostic_key(diagnostic)
        if key in seen:
            continue
        merged.append(diagnostic)
        seen.add(key)
    return merged


def _diagnostic_key(diagnostic: Diagnostic) -> tuple:
    span = None
    if diagnostic.span is not None:
        span = (
            diagnostic.span.filename,
            diagnostic.span.start_offset,
            diagnostic.span.end_offset,
            diagnostic.span.start_line,
            diagnostic.span.start_column,
        )
    return (diagnostic.code, diagnostic.message, diagnostic.owner, diagnostic.target, span)
