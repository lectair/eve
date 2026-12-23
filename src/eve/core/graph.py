from __future__ import annotations

from dataclasses import dataclass, field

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
    holes: dict[str, HoleEntity] = field(default_factory=dict)
    nodes: dict[str, GraphNode] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    reverse: dict[str, list[Edge]] = field(default_factory=dict)
    next_id: int = 1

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

        cloned = SemanticGraph(revision=self.revision, parent=self.parent, next_id=self.next_id)
        cloned.symbols = dict(self.symbols)
        cloned.records = {name: clone_record(record) for name, record in self.records.items()}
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
        cloned.nodes = dict(self.nodes)
        cloned.edges = list(self.edges)
        cloned.reverse = {key: list(value) for key, value in self.reverse.items()}
        for name, entity in self.functions.items():
            cloned.functions[name] = FunctionEntity(
                symbol_id=entity.symbol_id,
                name=entity.name,
                decl=clone_function(entity.decl),
                hole_ids=dict(entity.hole_ids),
            )
        return cloned
