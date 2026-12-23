from __future__ import annotations

from uuid import uuid4

from eve.ast import nodes as ast
from eve.core.graph import SemanticGraph
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.stamp import restamp_revision
from eve.operations.walk import iter_function_exprs

SEMANTIC_CODES = {"E02", "E03", "E05", "E06", "E12", "E23", "E24", "E25", "E27"}


def stale_base_diagnostic(
    current: int | None,
    requested: int | None,
    current_state: str | None = None,
    requested_state: str | None = None,
) -> Diagnostic:
    data = {"revision": current, "requested": requested, "retryable": False}
    if current_state is not None or requested_state is not None:
        data["state_id"] = current_state
        data["requested_state_id"] = requested_state
    return Diagnostic(
        code="STALE_BASE",
        message=f"stale base revision {requested}; current revision is {current}",
        target=None if requested is None else str(requested),
        data=data,
    )


def foreign_candidate_diagnostic(expected: str, received: str) -> Diagnostic:
    return Diagnostic(
        code="E16",
        message="candidate belongs to a different program lineage",
        data={"expected_lineage": expected, "received_lineage": received},
    )


def consumed_candidate_diagnostic(status: str) -> Diagnostic:
    return Diagnostic(
        code="E16",
        message=f"candidate is {status} and cannot be reused",
        data={"status": status},
    )


def publication_conflicts(
    program: ResolvedProgram,
    touched_functions: set[str],
    touched_records: set[str],
) -> list[Diagnostic]:
    affected = affected_functions(program, touched_functions, touched_records)
    conflicts: list[Diagnostic] = []
    for diagnostic in program.diagnostics:
        if diagnostic.owner is None:
            conflicts.append(diagnostic)
            continue
        if diagnostic.owner in affected and diagnostic.code in SEMANTIC_CODES:
            conflicts.append(diagnostic)
    return conflicts


def affected_functions(
    program: ResolvedProgram,
    touched_functions: set[str],
    touched_records: set[str],
) -> set[str]:
    affected = set(touched_functions)
    if touched_records:
        for name, function in program.functions.items():
            if _uses_records(function.decl, program, touched_records):
                affected.add(name)
    callers: dict[str, set[str]] = {name: set() for name in program.functions}
    for name, function in program.functions.items():
        for callee in function.calls:
            if callee in callers:
                callers[callee].add(name)
    pending = list(affected)
    while pending:
        current = pending.pop()
        for caller in callers.get(current, ()):
            if caller not in affected:
                affected.add(caller)
                pending.append(caller)
    return affected


def touched_from_edit(graph: SemanticGraph, edit: ast.Edit | ast.Batch) -> tuple[set[str], set[str]]:
    functions: set[str] = set()
    records: set[str] = set()
    if isinstance(edit, ast.Batch):
        for inner in edit.edits:
            inner_functions, inner_records = touched_from_edit(graph, inner)
            functions.update(inner_functions)
            records.update(inner_records)
        return functions, records
    if isinstance(edit, ast.Replace):
        functions.add(edit.target.function)
    elif isinstance(edit, ast.Insert):
        functions.add(edit.function)
    elif isinstance(edit, ast.Resolve):
        for hole in graph.holes.values():
            if hole.name == edit.name:
                functions.add(hole.owner)
    elif isinstance(edit, ast.Rename):
        records.add(edit.record)
    elif isinstance(edit, (ast.Extend, ast.Remove)):
        records.add(edit.record)
    return functions, records


def _uses_records(function: ast.FunctionDef, program: ResolvedProgram, records: set[str]) -> bool:
    for param in function.params:
        if param.type_expr is not None and param.type_expr.name in records:
            return True
    for expr in iter_function_exprs(function):
        if isinstance(expr, ast.Call) and expr.callee in records:
            return True
        if isinstance(expr, ast.Name) and expr.name in records:
            return True
    signature = program.signatures.get(function.name)
    if signature is not None:
        for ty in [*signature.params, signature.result]:
            if _type_uses_record(ty, records):
                return True
    return False


def _type_uses_record(ty, records: set[str]) -> bool:
    if ty is None:
        return False
    if getattr(ty, "kind", None) == "Record" and ty.name in records:
        return True
    if getattr(ty, "kind", None) == "List":
        return _type_uses_record(ty.elem, records)
    return False


def adopt_graph(target: SemanticGraph, source: SemanticGraph) -> None:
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
    target.state_id = source.state_id
    target.parent_state_id = source.parent_state_id
    target.revision = source.revision
    target.parent = source.parent


def publish_structural(graph: SemanticGraph) -> None:
    graph.parent = graph.revision
    graph.parent_state_id = graph.state_id
    graph.revision += 1
    graph.state_id = uuid4().hex
    restamp_revision(graph)


def confirm_graph(
    graph: SemanticGraph,
    module: ast.Module,
    diagnostics: list[Diagnostic],
    touched_functions: set[str],
    touched_records: set[str],
) -> tuple[ResolvedProgram, list[Diagnostic]]:
    from eve.core.load import analyze_graph

    resolved = analyze_graph(graph, module, diagnostics)
    conflicts = publication_conflicts(resolved, touched_functions, touched_records)
    return resolved, conflicts


def reject_publication(
    program: ResolvedProgram,
    diagnostics: list[Diagnostic],
) -> ResolvedProgram:
    from eve.core.load import analyze_graph

    failed = analyze_graph(
        program.graph.copy(),
        program.module,
        list(program.resolve_diagnostics) + diagnostics,
    )
    failed.revision = program.revision
    failed.failed_publication = True
    return failed
