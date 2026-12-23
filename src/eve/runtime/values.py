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


@dataclass(frozen=True)
class ListValue:
    items: tuple[Value, ...]
    type_name: str = "List"


@dataclass(frozen=True)
class RecordValue:
    name: str
    fields: tuple[tuple[str, Value], ...]
    type_name: str = "Record"

    def get(self, field: str) -> Value | None:
        for key, value in self.fields:
            if key == field:
                return value
        return None


Value = IntValue | BoolValue | StrValue | ListValue | RecordValue


def type_name(value: Value) -> str:
    if isinstance(value, ListValue):
        if not value.items:
            return "List"
        return f"{type_name(value.items[0])}[]"
    if isinstance(value, RecordValue):
        return value.name
    return value.type_name


def to_json(value: Value) -> Any:
    if isinstance(value, ListValue):
        return [to_json(item) for item in value.items]
    if isinstance(value, RecordValue):
        return {name: to_json(item) for name, item in value.fields}
    return value.value
