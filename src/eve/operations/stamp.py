from __future__ import annotations

from eve.ast import nodes as ast
from eve.core.graph import GraphNode, SemanticGraph
from eve.operations.walk import iter_nodes

# Stable semantic identities live in graph.symbols. Revision-bound AST
# selectors live in graph.nodes only while they belong to the current stamp.
_STABLE_KINDS = {"function", "record", "field", "hole"}


def stamp_graph(graph: SemanticGraph) -> None:
    graph.nodes = {
        symbol.symbol_id: GraphNode(
            node_id=symbol.symbol_id,
            kind=symbol.kind,
            owner=symbol.owner,
            span=symbol.span,
        )
        for symbol in graph.symbols.values()
        if symbol.kind in _STABLE_KINDS
    }
    for record in graph.records.values():
        _stamp_record(graph, record)
    for entity in graph.functions.values():
        _stamp_function(graph, entity.decl)


def _stamp_record(graph: SemanticGraph, record: ast.RecordDef) -> None:
    record.node_id = graph.record_ids.get(record.name) or _alloc_node(graph, "record", None, record)
    graph.nodes[record.node_id] = GraphNode(
        node_id=record.node_id, kind="record", owner=None, span=record.span
    )
    field_ids = graph.field_ids.setdefault(record.name, {})
    for field in record.fields:
        field_id = field_ids.get(field.name)
        if field_id is None:
            field_id = _alloc_node(graph, "field", record.name, field)
            field_ids[field.name] = field_id
        field.node_id = field_id
        graph.nodes[field_id] = GraphNode(
            node_id=field_id, kind="field", owner=record.name, span=field.span
        )
        if field.type_expr.node_id is None:
            field.type_expr.node_id = _alloc_node(graph, "type", record.name, field.type_expr)


def _stamp_function(graph: SemanticGraph, function: ast.FunctionDef) -> None:
    if function.node_id is None:
        function.node_id = _alloc_node(graph, "function", None, function)
    for node in iter_nodes(function):
        if node.node_id is None:
            node.node_id = _alloc_node(graph, node.kind, function.name, node)
        graph.nodes[node.node_id] = GraphNode(
            node_id=node.node_id,
            kind=node.kind,
            owner=function.name,
            span=node.span,
        )


def _alloc_node(graph: SemanticGraph, kind: str, owner: str | None, node: ast.Node) -> str:
    node_id = f"{graph.state_id}:r{graph.revision}:n{graph.next_node}"
    graph.next_node += 1
    graph.nodes[node_id] = GraphNode(node_id=node_id, kind=kind, owner=owner, span=node.span)
    return node_id


def restamp_revision(graph: SemanticGraph) -> None:
    graph.next_node = 1
    for record in graph.records.values():
        record.node_id = None
        for field in record.fields:
            field.node_id = None
            field.type_expr.node_id = None
    for entity in graph.functions.values():
        for node in iter_nodes(entity.decl):
            node.node_id = None
    stamp_graph(graph)
