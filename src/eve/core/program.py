from __future__ import annotations

from dataclasses import dataclass, field

from eve.ast.nodes import FunctionDef, Module, RecordDef
from eve.core.graph import SemanticGraph
from eve.diagnostics.diagnostic import Diagnostic


@dataclass
class ResolvedFunction:
    name: str
    decl: FunctionDef
    param_names: tuple[str, ...]
    calls: tuple[str, ...]
    has_hole: bool
    unsupported: tuple[str, ...]
    symbol_id: str = ""


@dataclass
class ResolvedProgram:
    module: Module
    functions: dict[str, ResolvedFunction]
    records: dict[str, RecordDef]
    diagnostics: list[Diagnostic] = field(default_factory=list)
    resolve_diagnostics: list[Diagnostic] = field(default_factory=list)
    revision: int | None = None
    graph: SemanticGraph | None = None
    pending_references: tuple[str, ...] = ()
    signatures: dict = field(default_factory=dict)
    failed_publication: bool = False

    @property
    def ok(self) -> bool:
        return not self.diagnostics

    def apply_source(self, text: str) -> ResolvedProgram:
        from eve.core.load import apply_source

        return apply_source(self, text)
