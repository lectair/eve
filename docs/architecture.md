# eve architecture (implemented)

This document describes the implementation as it exists after milestones 1 and 2. Later sections of the specification remain unimplemented.

## Pipeline

```text
.eve source
  -> lexer (UTF-8, indentation, spans)
  -> Lark parser
  -> recoverable AST
  -> symbol resolution
  -> prepare(snapshot, entry)
  -> interpreter
  -> JSON value or diagnostic
```

The interpreter walks resolved AST nodes through a read-only execution view. There is no separate bytecode or native backend.

## Lexing and parsing

`eve.parser.lexer` tokenizes UTF-8 text, normalizes CRLF to LF, rejects tab indentation, and emits `NL` / `INDENT` / `DEDENT`. Four spaces make one level. Empty lines and `#` comments do not change indentation. Newlines inside `()` or `[]` are ignored. A later line that starts with `.` at a deeper indent continues the previous expression.

A UTF-8 BOM is skipped. After `.`, reserved words are accepted as selector names.

`eve.parser.parser` feeds those tokens to Lark using `src/eve/parser/eve.lark`, which follows specification §8.1. The transformer builds explicit AST nodes with source spans.

If the full file does not parse, the parser splits top-level items and keeps later valid declarations. Malformed regions become `ErrorRegion` nodes. `parse_source(..., complete=False)` marks end-of-input failures as incomplete rather than confirmed syntax errors.

## AST

`eve.ast.nodes` defines declarations, statements, expressions, edit operations, and error regions. Edit nodes are parsed so milestone 3 can apply them. They are not executed.

## Symbol resolution

`eve.core.resolve` registers functions and records, then resolves names in each body. Forward references are allowed. Parameters and earlier local assignments are in scope. A function name cannot be used as a value. Call arity is checked for positional arguments.

Holes are recorded on the function. They are not yet stored in a persistent semantic graph.

## Execution snapshot

`prepare(program, entry)` selects the entry function and its reachable callees. Parse and resolution errors block preparation. A hole blocks execution only when it is reachable from the entry. Unreachable holes still fail `check`.

`execute(executable, input, limits)` creates a fresh execution state: locals, call depth, and step budget. Recursive or nested calls get independent frames. Arguments are evaluated left to right, once. A later edit cannot change an already prepared executable; milestone 3 will rely on this isolation.

The interpreter does not reparse source, apply edits, or use Python `eval`/`exec`. Integer division uses floor semantics. `Bool` is not coerced to `Int`.

## Diagnostics

Diagnostics carry a stable code, message, span, and optional target/expected/received fields. Current codes used by milestones 1–2:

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
| E14 | Structural edit parsed but not applied yet |
| E20 | Division by zero |
| E21 | Step limit |
| E22 | Depth limit |
| E23 | Missing return |
| U01 | Parsed construct not executable in this milestone |

## CLI

`eve run FILE` reads the file from disk, prepares `main`, executes it, and prints the JSON result.  
`eve check FILE` parses and resolves without executing.  
`eve build` exits 2 and reports that compilation is reserved.

Sessions, JSON-RPC, context views, and SQLite persistence are not implemented yet.

## Future backend boundary

A later compiler can consume the same prepared, validated snapshot. Stable function names, resolved calls, spans, and inferred information from later milestones should be preserved. No compilation cache exists in this revision.
