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
    parse_diagnostics = [
        diagnostic
        for diagnostic in program.diagnostics
        if diagnostic.owner is None and diagnostic.code in {"E01", "E02"}
    ]
    return graph, parse_diagnostics, program.failed_publication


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
    parse_diagnostics = [item for item in persisted if item.code in {"E01", "E02"} and item.owner is None]
    module = Module(filename=filename, source=source, items=[], diagnostics=[])
    program = analyze_graph(graph, module, parse_diagnostics)
    program.failed_publication = failed_publication
    return program


def persist_program(program: ResolvedProgram) -> tuple[str, str]:
    if program.graph is None:
        raise ValueError("program has no semantic graph")
    parse_diagnostics = [
        diagnostic
        for diagnostic in program.diagnostics
        if diagnostic.owner is None and diagnostic.code in {"E01", "E02"}
    ]
    return dumps_graph(program.graph), dumps_diagnostics(parse_diagnostics)
