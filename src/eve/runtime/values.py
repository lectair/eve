from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class IntValue:
    value: int
    type_name: str = "Int"


@dataclass(frozen=True)
class BoolValue:
    value: bool
    type_name: str = "Bool"


@dataclass(frozen=True)
class StrValue:
    value: str
    type_name: str = "Str"


Value = IntValue | BoolValue | StrValue


def type_name(value: Value) -> str:
    return value.type_name


def to_json(value: Value) -> Any:
    return value.value
