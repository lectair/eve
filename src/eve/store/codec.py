from __future__ import annotations

import json
from typing import Any

from eve.ast import nodes as ast
from eve.core.graph import Edge, FunctionEntity, GraphNode, HoleEntity, SemanticGraph, Symbol
from eve.diagnostics.diagnostic import Diagnostic, Span

CODEC_VERSION = 1


class CodecError(ValueError):
    pass


def dumps_graph(graph: SemanticGraph) -> str:
    return json.dumps(encode_graph(graph), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def loads_graph(payload: str) -> SemanticGraph:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise CodecError(f"invalid graph payload: {exc.msg}") from exc
    return decode_graph(data)


def encode_graph(graph: SemanticGraph) -> dict[str, Any]:
    return {
        "codec": CODEC_VERSION,
        "revision": graph.revision,
        "parent": graph.parent,
        "next_id": graph.next_id,
        "next_node": graph.next_node,
        "lineage_id": graph.lineage_id,
        "state_id": graph.state_id,
        "parent_state_id": graph.parent_state_id,
        "symbols": [_encode_symbol(symbol) for symbol in graph.symbols.values()],
        "functions": [_encode_function_entity(entity) for entity in graph.functions.values()],
        "records": [_encode_record(record) for record in graph.records.values()],
        "record_ids": dict(graph.record_ids),
        "field_ids": {name: dict(fields) for name, fields in graph.field_ids.items()},
        "holes": [_encode_hole(hole) for hole in graph.holes.values()],
        "nodes": [_encode_graph_node(node) for node in graph.nodes.values()],
        "edges": [{"source": edge.source, "target": edge.target, "kind": edge.kind} for edge in graph.edges],
        "reverse": {
            key: [{"source": edge.source, "target": edge.target, "kind": edge.kind} for edge in edges]
            for key, edges in graph.reverse.items()
        },
    }


def decode_graph(data: dict[str, Any]) -> SemanticGraph:
    if not isinstance(data, dict):
        raise CodecError("graph payload must be an object")
    if data.get("codec") != CODEC_VERSION:
        raise CodecError(f"unsupported graph codec {data.get('codec')!r}")
    graph = SemanticGraph(
        revision=int(data["revision"]),
        parent=data["parent"],
        next_id=int(data["next_id"]),
        next_node=int(data["next_node"]),
        lineage_id=str(data["lineage_id"]),
        state_id=str(data["state_id"]),
        parent_state_id=data.get("parent_state_id"),
    )
    graph.symbols = {}
    for item in data.get("symbols", []):
        symbol = _decode_symbol(item)
        graph.symbols[symbol.symbol_id] = symbol
    graph.functions = {}
    for item in data.get("functions", []):
        entity = _decode_function_entity(item)
        graph.functions[entity.name] = entity
    graph.records = {}
    for item in data.get("records", []):
        record = _decode_record(item)
        graph.records[record.name] = record
    graph.record_ids = {str(name): str(value) for name, value in dict(data.get("record_ids", {})).items()}
    graph.field_ids = {
        str(name): {str(field): str(field_id) for field, field_id in dict(fields).items()}
        for name, fields in dict(data.get("field_ids", {})).items()
    }
    graph.holes = {}
    for item in data.get("holes", []):
        hole = _decode_hole(item)
        graph.holes[hole.symbol_id] = hole
    graph.nodes = {}
    for item in data.get("nodes", []):
        node = _decode_graph_node(item)
        graph.nodes[node.node_id] = node
    graph.edges = [
        Edge(source=str(edge["source"]), target=str(edge["target"]), kind=str(edge["kind"]))
        for edge in data.get("edges", [])
    ]
    graph.reverse = {
        str(key): [
            Edge(source=str(edge["source"]), target=str(edge["target"]), kind=str(edge["kind"]))
            for edge in edges
        ]
        for key, edges in dict(data.get("reverse", {})).items()
    }
    return graph


def dumps_diagnostics(diagnostics: list[Diagnostic]) -> str:
    return json.dumps([_encode_diagnostic(item) for item in diagnostics], ensure_ascii=False, separators=(",", ":"))


def loads_diagnostics(payload: str) -> list[Diagnostic]:
    if not payload:
        return []
    data = json.loads(payload)
    return [_decode_diagnostic(item) for item in data]


def encode_span(span: Span | None) -> dict[str, Any] | None:
    if span is None:
        return None
    return {
        "filename": span.filename,
        "start_offset": span.start_offset,
        "end_offset": span.end_offset,
        "start_line": span.start_line,
        "start_column": span.start_column,
        "end_line": span.end_line,
        "end_column": span.end_column,
    }


def decode_span(data: dict[str, Any] | None) -> Span:
    if not data:
        return Span("<persisted>", 0, 0, 1, 1, 1, 1)
    return Span(
        filename=str(data["filename"]),
        start_offset=int(data["start_offset"]),
        end_offset=int(data["end_offset"]),
        start_line=int(data["start_line"]),
        start_column=int(data["start_column"]),
        end_line=int(data["end_line"]),
        end_column=int(data["end_column"]),
    )


def _encode_symbol(symbol: Symbol) -> dict[str, Any]:
    return {
        "symbol_id": symbol.symbol_id,
        "name": symbol.name,
        "kind": symbol.kind,
        "owner": symbol.owner,
        "span": encode_span(symbol.span),
    }


def _decode_symbol(data: dict[str, Any]) -> Symbol:
    return Symbol(
        symbol_id=str(data["symbol_id"]),
        name=str(data["name"]),
        kind=str(data["kind"]),
        owner=data.get("owner"),
        span=None if data.get("span") is None else decode_span(data.get("span")),
    )


def _encode_function_entity(entity: FunctionEntity) -> dict[str, Any]:
    return {
        "symbol_id": entity.symbol_id,
        "name": entity.name,
        "decl": _encode_function(entity.decl),
        "hole_ids": dict(entity.hole_ids),
    }


def _decode_function_entity(data: dict[str, Any]) -> FunctionEntity:
    return FunctionEntity(
        symbol_id=str(data["symbol_id"]),
        name=str(data["name"]),
        decl=_decode_function(data["decl"]),
        hole_ids={str(name): str(hole_id) for name, hole_id in dict(data.get("hole_ids", {})).items()},
    )


def _encode_hole(hole: HoleEntity) -> dict[str, Any]:
    return {
        "symbol_id": hole.symbol_id,
        "name": hole.name,
        "owner": hole.owner,
        "span": encode_span(hole.span),
        "resolved": hole.resolved,
    }


def _decode_hole(data: dict[str, Any]) -> HoleEntity:
    return HoleEntity(
        symbol_id=str(data["symbol_id"]),
        name=str(data["name"]),
        owner=str(data["owner"]),
        span=decode_span(data.get("span")),
        resolved=bool(data.get("resolved", False)),
    )


def _encode_graph_node(node: GraphNode) -> dict[str, Any]:
    return {
        "node_id": node.node_id,
        "kind": node.kind,
        "owner": node.owner,
        "span": encode_span(node.span),
    }


def _decode_graph_node(data: dict[str, Any]) -> GraphNode:
    return GraphNode(
        node_id=str(data["node_id"]),
        kind=str(data["kind"]),
        owner=data.get("owner"),
        span=None if data.get("span") is None else decode_span(data.get("span")),
    )


def _encode_diagnostic(diagnostic: Diagnostic) -> dict[str, Any]:
    payload = diagnostic.to_dict()
    if diagnostic.owner is not None:
        payload["owner"] = diagnostic.owner
    if diagnostic.span is not None:
        payload["span"] = encode_span(diagnostic.span)
    return payload


def _decode_diagnostic(data: dict[str, Any]) -> Diagnostic:
    span = None
    if data.get("span") is not None:
        span_data = data["span"]
        if "start_offset" in span_data:
            span = decode_span(span_data)
        else:
            span = Span(
                filename=str(span_data.get("file", "<persisted>")),
                start_offset=int(span_data.get("start", 0)),
                end_offset=int(span_data.get("end", 0)),
                start_line=int(span_data.get("line", 1)),
                start_column=int(span_data.get("column", 1)),
                end_line=int(span_data.get("line", 1)),
                end_column=int(span_data.get("column", 1)),
            )
    return Diagnostic(
        code=str(data["code"]),
        message=str(data.get("message", "")),
        span=span,
        target=data.get("target"),
        expected=data.get("expected"),
        received=data.get("received"),
        incomplete=bool(data.get("incomplete", False)),
        data=dict(data.get("data") or {}),
        owner=data.get("owner"),
    )


def _encode_type(type_expr: ast.TypeExpr | None) -> dict[str, Any] | None:
    if type_expr is None:
        return None
    return {
        "kind": "type",
        "span": encode_span(type_expr.span),
        "node_id": type_expr.node_id,
        "name": type_expr.name,
        "list_depth": type_expr.list_depth,
    }


def _decode_type(data: dict[str, Any] | None) -> ast.TypeExpr | None:
    if data is None:
        return None
    return ast.TypeExpr(
        span=decode_span(data.get("span")),
        name=str(data["name"]),
        list_depth=int(data.get("list_depth", 0)),
        node_id=data.get("node_id"),
    )


def _encode_param(param: ast.Param) -> dict[str, Any]:
    return {
        "kind": "param",
        "span": encode_span(param.span),
        "node_id": param.node_id,
        "name": param.name,
        "type_expr": _encode_type(param.type_expr),
    }


def _decode_param(data: dict[str, Any]) -> ast.Param:
    return ast.Param(
        span=decode_span(data.get("span")),
        name=str(data["name"]),
        type_expr=_decode_type(data.get("type_expr")),
        node_id=data.get("node_id"),
    )


def _encode_field(field: ast.Field) -> dict[str, Any]:
    return {
        "kind": "field",
        "span": encode_span(field.span),
        "node_id": field.node_id,
        "name": field.name,
        "type_expr": _encode_type(field.type_expr),
    }


def _decode_field(data: dict[str, Any]) -> ast.Field:
    type_expr = _decode_type(data.get("type_expr"))
    if type_expr is None:
        raise CodecError("record field is missing a type")
    return ast.Field(
        span=decode_span(data.get("span")),
        name=str(data["name"]),
        type_expr=type_expr,
        node_id=data.get("node_id"),
    )


def _encode_record(record: ast.RecordDef) -> dict[str, Any]:
    return {
        "kind": "record",
        "span": encode_span(record.span),
        "node_id": record.node_id,
        "name": record.name,
        "fields": [_encode_field(field) for field in record.fields],
    }


def _decode_record(data: dict[str, Any]) -> ast.RecordDef:
    return ast.RecordDef(
        span=decode_span(data.get("span")),
        name=str(data["name"]),
        fields=[_decode_field(field) for field in data.get("fields", [])],
        node_id=data.get("node_id"),
    )


def _encode_function(function: ast.FunctionDef) -> dict[str, Any]:
    return {
        "kind": "function",
        "span": encode_span(function.span),
        "node_id": function.node_id,
        "name": function.name,
        "params": [_encode_param(param) for param in function.params],
        "body": _encode_block(function.body),
        "compact": function.compact,
    }


def _decode_function(data: dict[str, Any]) -> ast.FunctionDef:
    return ast.FunctionDef(
        span=decode_span(data.get("span")),
        name=str(data["name"]),
        params=[_decode_param(param) for param in data.get("params", [])],
        body=_decode_block(data["body"]),
        compact=bool(data.get("compact", False)),
        node_id=data.get("node_id"),
    )


def _encode_block(block: ast.Block) -> dict[str, Any]:
    return {
        "kind": "block",
        "span": encode_span(block.span),
        "node_id": block.node_id,
        "statements": [_encode_stmt(stmt) for stmt in block.statements],
    }


def _decode_block(data: dict[str, Any]) -> ast.Block:
    return ast.Block(
        span=decode_span(data.get("span")),
        statements=[_decode_stmt(stmt) for stmt in data.get("statements", [])],
        node_id=data.get("node_id"),
    )


def _encode_stmt(stmt: ast.Stmt) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "kind": stmt.kind,
        "span": encode_span(stmt.span),
        "node_id": stmt.node_id,
    }
    if isinstance(stmt, ast.Assign):
        payload["name"] = stmt.name
        payload["value"] = _encode_expr(stmt.value)
        return payload
    if isinstance(stmt, ast.Return):
        payload["value"] = _encode_expr(stmt.value)
        return payload
    if isinstance(stmt, ast.Hole):
        payload["name"] = stmt.name
        return payload
    if isinstance(stmt, ast.If):
        payload["condition"] = _encode_expr(stmt.condition)
        payload["then_block"] = _encode_block(stmt.then_block)
        payload["else_block"] = None if stmt.else_block is None else _encode_block(stmt.else_block)
        return payload
    if isinstance(stmt, ast.While):
        payload["condition"] = _encode_expr(stmt.condition)
        payload["body"] = _encode_block(stmt.body)
        return payload
    if isinstance(stmt, ast.For):
        payload["name"] = stmt.name
        payload["iterable"] = _encode_expr(stmt.iterable)
        payload["body"] = _encode_block(stmt.body)
        return payload
    if isinstance(stmt, ast.ErrorRegion):
        payload["message"] = stmt.message
        payload["fragment"] = stmt.fragment
        payload["incomplete"] = stmt.incomplete
        return payload
    raise CodecError(f"cannot encode statement {stmt.kind}")


def _decode_stmt(data: dict[str, Any]) -> ast.Stmt:
    kind = data.get("kind")
    span = decode_span(data.get("span"))
    node_id = data.get("node_id")
    if kind == "assign":
        return ast.Assign(span=span, name=str(data["name"]), value=_decode_expr(data["value"]), node_id=node_id)
    if kind == "return":
        return ast.Return(span=span, value=_decode_expr(data["value"]), node_id=node_id)
    if kind == "hole":
        return ast.Hole(span=span, name=str(data["name"]), node_id=node_id)
    if kind == "if":
        else_block = None if data.get("else_block") is None else _decode_block(data["else_block"])
        return ast.If(
            span=span,
            condition=_decode_expr(data["condition"]),
            then_block=_decode_block(data["then_block"]),
            else_block=else_block,
            node_id=node_id,
        )
    if kind == "while":
        return ast.While(
            span=span,
            condition=_decode_expr(data["condition"]),
            body=_decode_block(data["body"]),
            node_id=node_id,
        )
    if kind == "for":
        return ast.For(
            span=span,
            name=str(data["name"]),
            iterable=_decode_expr(data["iterable"]),
            body=_decode_block(data["body"]),
            node_id=node_id,
        )
    if kind == "error":
        return ast.ErrorRegion(
            span=span,
            message=str(data.get("message", "")),
            fragment=str(data.get("fragment", "")),
            incomplete=bool(data.get("incomplete", False)),
            node_id=node_id,
        )
    raise CodecError(f"cannot decode statement {kind!r}")


def _encode_expr(expr: ast.Expr) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "kind": expr.kind,
        "span": encode_span(expr.span),
        "node_id": expr.node_id,
    }
    if isinstance(expr, ast.IntLit):
        payload["value"] = expr.value
        return payload
    if isinstance(expr, ast.StrLit):
        payload["value"] = expr.value
        return payload
    if isinstance(expr, ast.BoolLit):
        payload["value"] = expr.value
        return payload
    if isinstance(expr, ast.Name):
        payload["name"] = expr.name
        payload["binding"] = expr.binding
        payload["resolved"] = expr.resolved
        return payload
    if isinstance(expr, ast.ImplicitField):
        payload["name"] = expr.name
        return payload
    if isinstance(expr, ast.Unary):
        payload["op"] = expr.op
        payload["operand"] = _encode_expr(expr.operand)
        return payload
    if isinstance(expr, ast.Binary):
        payload["op"] = expr.op
        payload["left"] = _encode_expr(expr.left)
        payload["right"] = _encode_expr(expr.right)
        return payload
    if isinstance(expr, ast.Call):
        payload["callee"] = expr.callee
        payload["args"] = [_encode_arg(arg) for arg in expr.args]
        payload["callee_kind"] = expr.callee_kind
        payload["resolved"] = expr.resolved
        return payload
    if isinstance(expr, ast.MethodCall):
        payload["receiver"] = _encode_expr(expr.receiver)
        payload["name"] = expr.name
        payload["args"] = None if expr.args is None else [_encode_arg(arg) for arg in expr.args]
        return payload
    if isinstance(expr, ast.Index):
        payload["receiver"] = _encode_expr(expr.receiver)
        payload["index"] = _encode_expr(expr.index)
        return payload
    if isinstance(expr, ast.ListLit):
        payload["elements"] = [_encode_expr(item) for item in expr.elements]
        return payload
    raise CodecError(f"cannot encode expression {expr.kind}")


def _decode_expr(data: dict[str, Any]) -> ast.Expr:
    kind = data.get("kind")
    span = decode_span(data.get("span"))
    node_id = data.get("node_id")
    if kind == "int":
        return ast.IntLit(span=span, value=int(data["value"]), node_id=node_id)
    if kind == "str":
        return ast.StrLit(span=span, value=str(data["value"]), node_id=node_id)
    if kind == "bool":
        return ast.BoolLit(span=span, value=bool(data["value"]), node_id=node_id)
    if kind == "name":
        return ast.Name(
            span=span,
            name=str(data["name"]),
            binding=data.get("binding"),
            resolved=data.get("resolved"),
            node_id=node_id,
        )
    if kind == "implicit_field":
        return ast.ImplicitField(span=span, name=str(data["name"]), node_id=node_id)
    if kind == "unary":
        return ast.Unary(span=span, op=str(data["op"]), operand=_decode_expr(data["operand"]), node_id=node_id)
    if kind == "binary":
        return ast.Binary(
            span=span,
            op=str(data["op"]),
            left=_decode_expr(data["left"]),
            right=_decode_expr(data["right"]),
            node_id=node_id,
        )
    if kind == "call":
        return ast.Call(
            span=span,
            callee=str(data["callee"]),
            args=[_decode_arg(arg) for arg in data.get("args", [])],
            callee_kind=str(data.get("callee_kind", "function")),
            resolved=data.get("resolved"),
            node_id=node_id,
        )
    if kind == "method_call":
        args = data.get("args")
        return ast.MethodCall(
            span=span,
            receiver=_decode_expr(data["receiver"]),
            name=str(data["name"]),
            args=None if args is None else [_decode_arg(arg) for arg in args],
            node_id=node_id,
        )
    if kind == "index":
        return ast.Index(
            span=span,
            receiver=_decode_expr(data["receiver"]),
            index=_decode_expr(data["index"]),
            node_id=node_id,
        )
    if kind == "list":
        return ast.ListLit(
            span=span,
            elements=[_decode_expr(item) for item in data.get("elements", [])],
            node_id=node_id,
        )
    raise CodecError(f"cannot decode expression {kind!r}")


def _encode_arg(arg: ast.Arg) -> dict[str, Any]:
    return {
        "kind": "arg",
        "span": encode_span(arg.span),
        "node_id": arg.node_id,
        "name": arg.name,
        "value": _encode_expr(arg.value),
    }


def _decode_arg(data: dict[str, Any]) -> ast.Arg:
    return ast.Arg(
        span=decode_span(data.get("span")),
        value=_decode_expr(data["value"]),
        name=data.get("name"),
        node_id=data.get("node_id"),
    )
