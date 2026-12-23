from __future__ import annotations

from eve.ast import nodes as ast
from eve.ast.clone import clone_expr, clone_record, clone_stmt
from eve.core.graph import FunctionEntity, HoleEntity, SemanticGraph, Symbol
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.arguments import apply_argument_replace
from eve.operations.insert import apply_insert
from eve.operations.rename import apply_rename
from eve.operations.select import select_replace_target
from eve.operations.stamp import stamp_graph


def apply_edits(graph: SemanticGraph, edits: list[ast.Edit | ast.Batch]) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for edit in edits:
        diagnostics.extend(apply_edit(graph, edit))
        if diagnostics:
            return diagnostics
    return diagnostics


def apply_edit(
    graph: SemanticGraph,
    edit: ast.Edit | ast.Batch,
    program: ResolvedProgram | None = None,
) -> list[Diagnostic]:
    stamp_graph(graph)
    if isinstance(edit, ast.Batch):
        return [
            Diagnostic(
                code="E14",
                message="nested begin/commit batches are not valid",
                span=edit.span,
            )
        ]
    if isinstance(edit, ast.Resolve):
        return _apply_resolve(graph, edit)
    if isinstance(edit, ast.Replace):
        return _apply_replace(graph, edit)
    if isinstance(edit, ast.Insert):
        return apply_insert(graph, edit, _register_holes)
    if isinstance(edit, ast.Rename):
        analyzed = program if program is not None else _analyze(graph)
        return apply_rename(graph, edit, analyzed)
    return [
        Diagnostic(
            code="E14",
            message=f"{edit.kind} is parsed but not applied in milestone 5A",
            span=edit.span,
        )
    ]


def apply_node_replace(
    graph: SemanticGraph,
    node_id: str,
    revision: int,
    value: ast.Expr,
    span=None,
) -> list[Diagnostic]:
    if revision != graph.revision or not node_id.startswith(f"{graph.state_id}:"):
        return [
            Diagnostic(
                code="E16",
                message=f"node selector {node_id} is not valid for revision {graph.revision}",
                span=span,
                target=node_id,
                data={
                    "revision": graph.revision,
                    "requested": revision,
                    "state_id": graph.state_id,
                },
            )
        ]
    stamp_graph(graph)
    node = _find_graph_node(graph, node_id)
    if node is None:
        return [
            Diagnostic(
                code="E16",
                message=f"unknown node selector {node_id}",
                span=span,
                target=node_id,
                data={"revision": graph.revision},
            )
        ]
    replacement = clone_expr(value)
    if isinstance(node, ast.Return):
        node.value = replacement
        return []
    if isinstance(node, ast.Arg):
        node.value = replacement
        return []
    if isinstance(node, ast.Call):
        if not isinstance(replacement, ast.Call):
            return [
                Diagnostic(
                    code="E16",
                    message="replacing a call requires a call expression",
                    span=span,
                    target=node_id,
                )
            ]
        node.callee = replacement.callee
        node.args = replacement.args
        node.callee_kind = replacement.callee_kind
        node.resolved = None
        return []
    if isinstance(node, ast.MethodCall):
        if not isinstance(replacement, ast.Call):
            return [
                Diagnostic(
                    code="E16",
                    message="replacing a method requires a call expression",
                    span=span,
                    target=node_id,
                )
            ]
        node.name = replacement.callee
        node.args = replacement.args
        return []
    return [
        Diagnostic(
            code="E16",
            message=f"node {node_id} is not an editable call, return, or argument",
            span=span,
            target=node_id,
        )
    ]


def _apply_resolve(graph: SemanticGraph, edit: ast.Resolve) -> list[Diagnostic]:
    matches = [
        hole
        for hole in graph.holes.values()
        if hole.name == edit.name and not hole.resolved
    ]
    if not matches:
        return [
            Diagnostic(
                code="E15",
                message=f"unknown or already resolved hole {edit.name}",
                span=edit.span,
                target=edit.name,
            )
        ]
    if len(matches) > 1:
        return [
            Diagnostic(
                code="E17",
                message=f"ambiguous hole {edit.name}",
                span=edit.span,
                target=edit.name,
                data={"candidates": [hole.owner for hole in matches], "revision": graph.revision},
            )
        ]
    hole = matches[0]
    function = graph.functions[hole.owner]
    if edit.value is not None:
        return [
            Diagnostic(
                code="E19",
                message=f"block hole {edit.name} must be resolved with a statement block",
                span=edit.span,
                target=edit.name,
            )
        ]
    if edit.body is None:
        return [
            Diagnostic(
                code="E15",
                message=f"resolve {edit.name} has no replacement",
                span=edit.span,
                target=edit.name,
            )
        ]
    replacement = [clone_stmt(stmt) for stmt in edit.body.statements]
    if not _replace_hole(function.decl.body.statements, edit.name, replacement):
        return [
            Diagnostic(
                code="E15",
                message=f"hole {edit.name} is no longer present",
                span=edit.span,
                target=edit.name,
            )
        ]
    hole.resolved = True
    function.hole_ids.pop(edit.name, None)
    for stmt in replacement:
        _register_holes(graph, function, stmt)
    return []


def _apply_replace(graph: SemanticGraph, edit: ast.Replace) -> list[Diagnostic]:
    target = edit.target
    if target.function not in graph.functions:
        return [
            Diagnostic(
                code="E18",
                message=f"edit target {target.function} is not declared",
                span=edit.span,
                target=target.function,
            )
        ]
    selected, diagnostics = select_replace_target(graph, target.function, target.selector, edit.span)
    if diagnostics:
        return diagnostics
    assert selected is not None
    if target.arg_index is not None or target.arg_name is not None:
        if isinstance(selected, ast.Return):
            return [
                Diagnostic(
                    code="E16",
                    message="return selectors do not take arguments",
                    span=edit.span,
                    target=f"{target.function}.{target.selector}",
                )
            ]
        return apply_argument_replace(graph, target, edit.value, selected, edit.span)

    replacement = clone_expr(edit.value)
    if isinstance(selected, ast.Return):
        selected.value = replacement
        return []
    if isinstance(selected, ast.Call):
        if not isinstance(replacement, ast.Call):
            return [
                Diagnostic(
                    code="E16",
                    message="replacing a call requires a call expression",
                    span=edit.span,
                    target=f"{target.function}.{target.selector}",
                )
            ]
        selected.callee = replacement.callee
        selected.args = replacement.args
        selected.callee_kind = replacement.callee_kind
        selected.resolved = None
        return []
    if not isinstance(replacement, ast.Call):
        return [
            Diagnostic(
                code="E16",
                message="replacing a method requires a call expression",
                span=edit.span,
                target=f"{target.function}.{target.selector}",
            )
        ]
    selected.name = replacement.callee
    selected.args = replacement.args
    return []


def register_function(graph: SemanticGraph, decl: ast.FunctionDef) -> list[Diagnostic]:
    if decl.name in graph.functions:
        return [
            Diagnostic(
                code="E02",
                message=f"duplicate function {decl.name}",
                span=decl.span,
                target=decl.name,
            )
        ]
    symbol_id = graph.alloc("fn")
    entity = FunctionEntity(symbol_id=symbol_id, name=decl.name, decl=decl)
    graph.functions[decl.name] = entity
    graph.symbols[symbol_id] = Symbol(
        symbol_id=symbol_id,
        name=decl.name,
        kind="function",
        owner=None,
        span=decl.span,
    )
    graph.nodes[symbol_id] = GraphNode_function(symbol_id, decl)
    decl.node_id = symbol_id
    for stmt in decl.body.statements:
        _register_holes(graph, entity, stmt)
    return []


def register_record(graph: SemanticGraph, record: ast.RecordDef) -> list[Diagnostic]:
    if record.name in graph.records:
        return [
            Diagnostic(
                code="E02",
                message=f"duplicate record {record.name}",
                span=record.span,
                target=record.name,
            )
        ]
    cloned = clone_record(record)
    symbol_id = graph.alloc("rec")
    graph.records[cloned.name] = cloned
    graph.record_ids[cloned.name] = symbol_id
    graph.symbols[symbol_id] = Symbol(
        symbol_id=symbol_id,
        name=cloned.name,
        kind="record",
        owner=None,
        span=cloned.span,
    )
    field_ids: dict[str, str] = {}
    seen: set[str] = set()
    diagnostics: list[Diagnostic] = []
    for field in cloned.fields:
        if field.name in seen:
            diagnostics.append(
                Diagnostic(
                    code="E02",
                    message=f"duplicate field {cloned.name}.{field.name}",
                    span=field.span,
                    target=f"{cloned.name}.{field.name}",
                )
            )
            continue
        seen.add(field.name)
        field_id = graph.alloc("fld")
        field_ids[field.name] = field_id
        field.node_id = field_id
        graph.symbols[field_id] = Symbol(
            symbol_id=field_id,
            name=field.name,
            kind="field",
            owner=cloned.name,
            span=field.span,
        )
    graph.field_ids[cloned.name] = field_ids
    cloned.node_id = symbol_id
    return diagnostics


def GraphNode_function(symbol_id: str, decl: ast.FunctionDef):
    from eve.core.graph import GraphNode

    return GraphNode(node_id=symbol_id, kind="function", owner=None, span=decl.span)


def _register_holes(graph: SemanticGraph, entity: FunctionEntity, stmt: ast.Stmt) -> None:
    if isinstance(stmt, ast.Hole):
        hole_id = graph.alloc("hole")
        entity.hole_ids[stmt.name] = hole_id
        graph.holes[hole_id] = HoleEntity(
            symbol_id=hole_id,
            name=stmt.name,
            owner=entity.name,
            span=stmt.span,
        )
        graph.symbols[hole_id] = Symbol(
            symbol_id=hole_id,
            name=stmt.name,
            kind="hole",
            owner=entity.name,
            span=stmt.span,
        )
        graph.add_edge(entity.symbol_id, hole_id, "contains")
        return
    if isinstance(stmt, ast.If):
        for inner in stmt.then_block.statements:
            _register_holes(graph, entity, inner)
        if stmt.else_block is not None:
            for inner in stmt.else_block.statements:
                _register_holes(graph, entity, inner)
    if isinstance(stmt, ast.While):
        for inner in stmt.body.statements:
            _register_holes(graph, entity, inner)
    if isinstance(stmt, ast.For):
        for inner in stmt.body.statements:
            _register_holes(graph, entity, inner)


def _replace_hole(statements: list[ast.Stmt], name: str, replacement: list[ast.Stmt]) -> bool:
    for index, stmt in enumerate(statements):
        if isinstance(stmt, ast.Hole) and stmt.name == name:
            statements[index : index + 1] = replacement
            return True
        if isinstance(stmt, ast.If):
            if _replace_hole(stmt.then_block.statements, name, replacement):
                return True
            if stmt.else_block is not None and _replace_hole(stmt.else_block.statements, name, replacement):
                return True
        if isinstance(stmt, ast.While) and _replace_hole(stmt.body.statements, name, replacement):
            return True
        if isinstance(stmt, ast.For) and _replace_hole(stmt.body.statements, name, replacement):
            return True
    return False


def _analyze(graph: SemanticGraph) -> ResolvedProgram:
    from eve.ast.nodes import Module
    from eve.core.resolve import resolve_graph
    from eve.types.infer import infer_program

    module = Module(filename="<edit>", source="", items=[], diagnostics=[])
    resolved = resolve_graph(graph, module, [])
    resolved.resolve_diagnostics = list(resolved.diagnostics)
    return infer_program(resolved)


def _find_graph_node(graph: SemanticGraph, node_id: str) -> ast.Node | None:
    from eve.operations.walk import iter_nodes

    for record in graph.records.values():
        if record.node_id == node_id:
            return record
        for field in record.fields:
            if field.node_id == node_id:
                return field
    for entity in graph.functions.values():
        for node in iter_nodes(entity.decl):
            if node.node_id == node_id:
                return node
    return None
