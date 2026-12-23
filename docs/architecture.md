# eve architecture (implemented)

This document describes the implementation as it exists after milestone 3. Later sections of the specification remain unimplemented.

## Pipeline

```text
.eve source
  -> lexer (UTF-8, indentation, spans)
  -> Lark parser
  -> recoverable AST
  -> load declarations and apply edits in order
  -> semantic graph
  -> symbol resolution
  -> prepare(snapshot, entry)
  -> interpreter
  -> JSON value or diagnostic
```

The interpreter walks a cloned, validated snapshot. It does not reparse source or apply edits.

## Lexing and parsing

`eve.parser.lexer` tokenizes UTF-8 text, normalizes CRLF to LF, rejects tab indentation, and emits `NL` / `INDENT` / `DEDENT`. Four spaces make one level. Empty lines and `#` comments do not change indentation. Newlines inside `()` or `[]` are ignored. A later line that starts with `.` at a deeper indent continues the previous expression.

A UTF-8 BOM is skipped. After `.`, reserved words are accepted as selector names.

`eve.parser.parser` feeds those tokens to Lark using `src/eve/parser/eve.lark`, which follows specification §8.1. The transformer builds explicit AST nodes with source spans.

If the full file does not parse, the parser splits top-level items and keeps later valid declarations. Malformed regions become `ErrorRegion` nodes. `parse_source(..., complete=False)` marks end-of-input failures as incomplete rather than confirmed syntax errors.

## Semantic graph

`eve.core.load` walks parsed items in source order:

1. Register each function or record and assign a stable identity.
2. Apply `resolve` and `replace` against entities already declared.
3. Resolve names on the resulting bodies.

Holes live in a separate namespace from values. A hole keeps its identity until it is resolved. Replacing a return expression does not change the owning function identity.

The graph stores symbols, function entities, holes, dependency edges, and reverse lookups. Each successful edit increments the revision counter. A failed edit leaves the previous in-memory revision unchanged.

`resolve` with a block splices those statements in place of the hole. `resolve name = expr` completes a statement hole with `return expr`.

`replace f.return` rewrites the unique return expression. `replace f.name` rewrites a unique call. Zero or several matches are rejected. Argument selectors remain unimplemented.

## Symbol resolution

After edits are applied, names are resolved against parameters, earlier locals, and declared functions. Forward references are allowed. A call to a function that is still missing is recorded as a pending reference and diagnosed as `E03` for a complete file load.

## Execution snapshot

`prepare(program, entry)` clones the reachable function bodies of one revision. A later edit cannot mutate that snapshot. A hole blocks execution only when it is reachable from the entry. Unreachable holes still fail `check`.

`execute(executable, input, limits)` creates a fresh execution state. Nested calls get independent frames. Arguments are evaluated left to right, once.

The interpreter does not reparse source, apply edits, or use Python `eval`/`exec`. Integer division uses floor semantics. `Bool` is not coerced to `Int`.

## Consolidation

`eve.core.consolidate` emits the current declarations in stable order, without edit history. Executable consolidation rejects remaining holes and pending references.

## Diagnostics

| Code | Meaning |
|---|---|
| E01 | Syntax or indentation error |
| E02 | Duplicate declaration |
| E03 | Undefined name, function, or record |
| E05 | Arity mismatch |
| E06 | Function used as a value |
| E10 | Missing `main` for `run` |
| E11 | Unresolved hole |
| E12 | Type error at runtime |
| E14 | Edit parsed but not implemented in this milestone |
| E15 | Unknown or already resolved hole |
| E16 | Edit target missing or invalid replacement |
| E17 | Ambiguous edit target |
| E18 | Edit target not declared yet |
| E20 | Division by zero |
| E21 | Step limit |
| E22 | Depth limit |
| E23 | Missing return |
| U01 | Parsed construct not executable in this milestone |

## CLI

`eve run FILE` reads the file from disk, applies its edits, prepares `main`, and prints the JSON result.  
`eve check FILE` analyzes without executing.  
`eve build` exits 2 and reports that compilation is reserved.

Sessions, JSON-RPC, context views, and SQLite persistence are not implemented yet.

## Future backend boundary

A later compiler can consume the same prepared snapshot. Function identity, resolved calls, and revision numbers are already recorded. No compilation cache exists in this revision.
