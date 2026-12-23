from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Ty:
    kind: str
    name: str = ""
    elem: Ty | None = None
    vid: int = -1

    def show(self) -> str:
        if self.kind == "List" and self.elem is not None:
            return f"{self.elem.show()}[]"
        if self.kind == "Var":
            return f"?{self.vid}"
        if self.kind == "Record":
            return self.name
        return self.kind


INT = Ty("Int")
BOOL = Ty("Bool")
STR = Ty("Str")


def list_of(elem: Ty) -> Ty:
    return Ty("List", elem=elem)


def record_of(name: str) -> Ty:
    return Ty("Record", name=name)


def var(vid: int) -> Ty:
    return Ty("Var", vid=vid)


def from_annotation(name: str, list_depth: int) -> Ty:
    current = INT if name == "Int" else BOOL if name == "Bool" else STR if name == "Str" else record_of(name)
    for _ in range(list_depth):
        current = list_of(current)
    return current
