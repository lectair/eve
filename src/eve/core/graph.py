from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4

from eve.ast.nodes import FunctionDef, RecordDef
from eve.diagnostics.diagnostic import Span


@dataclass
class Symbol:
    symbol_id: str
    name: str
    kind: str
    owner: str | None
    span: Span | None = None


@dataclass
class GraphNode:
    node_id: str
    kind: str
    owner: str | None
    span: Span | None = None


@dataclass
class Edge:
    source: str
    target: str
    kind: str


@dataclass
class FunctionEntity:
    symbol_id: str
    name: str
    decl: FunctionDef
    hole_ids: dict[str, str] = field(default_factory=dict)


@dataclass
class HoleEntity:
    symbol_id: str
    name: str
    owner: str
    span: Span
    resolved: bool = False


@dataclass
class SemanticGraph:
    revision: int
    parent: int | None
    symbols: dict[str, Symbol] = field(default_factory=dict)
    functions: dict[str, FunctionEntity] = field(default_factory=dict)
    records: dict[str, RecordDef] = field(default_factory=dict)
    record_ids: dict[str, str] = field(default_factory=dict)
    field_ids: dict[str, dict[str, str]] = field(default_factory=dict)
    holes: dict[str, HoleEntity] = field(default_factory=dict)
    nodes: dict[str, GraphNode] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    reverse: dict[str, list[Edge]] = field(default_factory=dict)
    next_id: int = 1
    next_node: int = 1
    lineage_id: str = field(default_factory=lambda: uuid4().hex)
    state_id: str = field(default_factory=lambda: uuid4().hex)
    parent_state_id: str | None = None

    def alloc(self, prefix: str) -> str:
        value = f"{prefix}:{self.next_id}"
        self.next_id += 1
        return value

    def add_edge(self, source: str, target: str, kind: str) -> None:
        edge = Edge(source=source, target=target, kind=kind)
        self.edges.append(edge)
        self.reverse.setdefault(target, []).append(edge)
        self.reverse.setdefault(source, [])

    def copy(self) -> SemanticGraph:
        from eve.ast.clone import clone_function, clone_record

        cloned = SemanticGraph(
            revision=self.revision,
            parent=self.parent,
            next_id=self.next_id,
            next_node=self.next_node,
            lineage_id=self.lineage_id,
            state_id=self.state_id,
            parent_state_id=self.parent_state_id,
        )
        cloned.symbols = {
            key: Symbol(
                symbol_id=symbol.symbol_id,
                name=symbol.name,
                kind=symbol.kind,
                owner=symbol.owner,
                span=symbol.span,
            )
            for key, symbol in self.symbols.items()
        }
        cloned.records = {name: clone_record(record) for name, record in self.records.items()}
        cloned.record_ids = dict(self.record_ids)
        cloned.field_ids = {name: dict(fields) for name, fields in self.field_ids.items()}
        cloned.holes = {
            key: HoleEntity(
                symbol_id=hole.symbol_id,
                name=hole.name,
                owner=hole.owner,
                span=hole.span,
                resolved=hole.resolved,
            )
            for key, hole in self.holes.items()
        }
        cloned.nodes = {
            key: GraphNode(node_id=node.node_id, kind=node.kind, owner=node.owner, span=node.span)
            for key, node in self.nodes.items()
        }
        cloned.edges = [Edge(source=edge.source, target=edge.target, kind=edge.kind) for edge in self.edges]
        cloned.reverse = {
            key: [Edge(source=edge.source, target=edge.target, kind=edge.kind) for edge in value]
            for key, value in self.reverse.items()
        }
        for name, entity in self.functions.items():
            cloned.functions[name] = FunctionEntity(
                symbol_id=entity.symbol_id,
                name=entity.name,
                decl=clone_function(entity.decl),
                hole_ids=dict(entity.hole_ids),
            )
        return cloned
