from __future__ import annotations

from dataclasses import dataclass, field

from eve.ast.nodes import FunctionDef, Module, RecordDef
from eve.diagnostics.diagnostic import Diagnostic


@dataclass
class ResolvedFunction:
    name: str
    decl: FunctionDef
    param_names: tuple[str, ...]
    calls: tuple[str, ...]
    has_hole: bool
    unsupported: tuple[str, ...]


@dataclass
class ResolvedProgram:
    module: Module
    functions: dict[str, ResolvedFunction]
    records: dict[str, RecordDef]
    diagnostics: list[Diagnostic] = field(default_factory=list)
    revision: int | None = None

    @property
    def ok(self) -> bool:
        return not self.diagnostics
