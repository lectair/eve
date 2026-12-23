from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union

from eve.diagnostics.diagnostic import Diagnostic, Span


@dataclass
class Node:
    span: Span
    kind: str = field(init=False)
    node_id: str | None = field(default=None, kw_only=True)


@dataclass
class TypeExpr(Node):
    name: str
    list_depth: int = 0

    def __post_init__(self) -> None:
        self.kind = "type"


@dataclass
class Param(Node):
    name: str
    type_expr: TypeExpr | None = None

    def __post_init__(self) -> None:
        self.kind = "param"


@dataclass
class Field(Node):
    name: str
    type_expr: TypeExpr

    def __post_init__(self) -> None:
        self.kind = "field"


@dataclass
class IntLit(Node):
    value: int

    def __post_init__(self) -> None:
        self.kind = "int"


@dataclass
class StrLit(Node):
    value: str

    def __post_init__(self) -> None:
        self.kind = "str"


@dataclass
class BoolLit(Node):
    value: bool

    def __post_init__(self) -> None:
        self.kind = "bool"


@dataclass
class Name(Node):
    name: str
    binding: str | None = None
    resolved: str | None = None

    def __post_init__(self) -> None:
        self.kind = "name"


@dataclass
class ImplicitField(Node):
    name: str

    def __post_init__(self) -> None:
        self.kind = "implicit_field"


@dataclass
class Unary(Node):
    op: str
    operand: Expr

    def __post_init__(self) -> None:
        self.kind = "unary"


@dataclass
class Binary(Node):
    op: str
    left: Expr
    right: Expr

    def __post_init__(self) -> None:
        self.kind = "binary"


@dataclass
class Arg(Node):
    value: Expr
    name: str | None = None

    def __post_init__(self) -> None:
        self.kind = "arg"


@dataclass
class Call(Node):
    callee: str
    args: list[Arg]
    callee_kind: str = "function"
    resolved: str | None = None

    def __post_init__(self) -> None:
        self.kind = "call"


@dataclass
class MethodCall(Node):
    receiver: Expr
    name: str
    args: list[Arg] | None

    def __post_init__(self) -> None:
        self.kind = "method_call"


@dataclass
class Index(Node):
    receiver: Expr
    index: Expr

    def __post_init__(self) -> None:
        self.kind = "index"


@dataclass
class ListLit(Node):
    elements: list[Expr]

    def __post_init__(self) -> None:
        self.kind = "list"


@dataclass
class Assign(Node):
    name: str
    value: Expr

    def __post_init__(self) -> None:
        self.kind = "assign"


@dataclass
class Return(Node):
    value: Expr

    def __post_init__(self) -> None:
        self.kind = "return"


@dataclass
class Hole(Node):
    name: str

    def __post_init__(self) -> None:
        self.kind = "hole"


@dataclass
class If(Node):
    condition: Expr
    then_block: Block
    else_block: Block | None = None

    def __post_init__(self) -> None:
        self.kind = "if"


@dataclass
class While(Node):
    condition: Expr
    body: Block

    def __post_init__(self) -> None:
        self.kind = "while"


@dataclass
class For(Node):
    name: str
    iterable: Expr
    body: Block

    def __post_init__(self) -> None:
        self.kind = "for"


@dataclass
class Block(Node):
    statements: list[Stmt]

    def __post_init__(self) -> None:
        self.kind = "block"


@dataclass
class FunctionDef(Node):
    name: str
    params: list[Param]
    body: Block
    compact: bool = False

    def __post_init__(self) -> None:
        self.kind = "function"


@dataclass
class RecordDef(Node):
    name: str
    fields: list[Field]

    def __post_init__(self) -> None:
        self.kind = "record"


@dataclass
class EditTarget(Node):
    function: str
    selector: str
    arg_index: int | None = None
    arg_name: str | None = None

    def __post_init__(self) -> None:
        self.kind = "target"


@dataclass
class Replace(Node):
    target: EditTarget
    value: Expr

    def __post_init__(self) -> None:
        self.kind = "replace"


@dataclass
class Insert(Node):
    function: str
    position: str
    anchor: str
    body: Block

    def __post_init__(self) -> None:
        self.kind = "insert"


@dataclass
class Resolve(Node):
    name: str
    body: Block | None = None
    value: Expr | None = None

    def __post_init__(self) -> None:
        self.kind = "resolve"


@dataclass
class Extend(Node):
    record: str
    field: Field

    def __post_init__(self) -> None:
        self.kind = "extend"


@dataclass
class Remove(Node):
    record: str
    field: str

    def __post_init__(self) -> None:
        self.kind = "remove"


@dataclass
class Rename(Node):
    record: str
    old: str
    new: str

    def __post_init__(self) -> None:
        self.kind = "rename"


@dataclass
class Batch(Node):
    edits: list[Edit]

    def __post_init__(self) -> None:
        self.kind = "batch"


@dataclass
class ErrorRegion(Node):
    message: str
    fragment: str
    incomplete: bool = False

    def __post_init__(self) -> None:
        self.kind = "error"


Expr = Union[
    IntLit,
    StrLit,
    BoolLit,
    Name,
    ImplicitField,
    Unary,
    Binary,
    Call,
    MethodCall,
    Index,
    ListLit,
]
Stmt = Union[Assign, Return, Hole, If, While, For, ErrorRegion]
Edit = Union[Replace, Insert, Resolve, Extend, Remove, Rename]
Item = Union[FunctionDef, RecordDef, Edit, Batch, ErrorRegion]


@dataclass
class Module:
    filename: str
    source: str
    items: list[Item]
    diagnostics: list[Diagnostic]
    incomplete: bool = False

    @property
    def functions(self) -> list[FunctionDef]:
        return [item for item in self.items if isinstance(item, FunctionDef)]

    @property
    def records(self) -> list[RecordDef]:
        return [item for item in self.items if isinstance(item, RecordDef)]
