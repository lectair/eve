# eve architecture (implemented)

This document describes the implementation as it exists after milestone 5B. Public patch/export/undo CLI commands remain unimplemented. Portable `.eve` execution still does not open SQLite.

## Pipeline

```text
.eve source
  -> lexer (UTF-8, indentation, spans)
  -> Lark parser
  -> recoverable AST
  -> load declarations and apply edits in order
  -> semantic graph
  -> symbol resolution
  -> type inference
  -> prepare(snapshot, entry)
  -> interpreter
  -> JSON value or diagnostic
```

The interpreter walks a cloned, validated snapshot. It does not reparse source, apply edits, or infer types again.

## Lexing and parsing

`eve.parser.lexer` tokenizes UTF-8 text, normalizes CRLF to LF, rejects tab indentation, and emits `NL` / `INDENT` / `DEDENT`. Four spaces make one level. Empty lines and `#` comments do not change indentation. Newlines inside `()` or `[]` are ignored. A later line that starts with `.` at a deeper indent continues the previous expression.

A UTF-8 BOM is skipped. After `.`, reserved words are accepted as selector names. `for` and `in` are control words. `min`, `max`, and `abs` remain ordinary names.

`eve.parser.parser` feeds those tokens to Lark using `src/eve/parser/eve.lark`, which follows specification §8.1. The transformer builds explicit AST nodes with source spans. String literals use JSON decoding and reject unpaired Unicode surrogates.

If the full file does not parse, the parser splits top-level items and keeps later valid declarations. Malformed regions become `ErrorRegion` nodes. `parse_source(..., complete=False)` marks end-of-input failures as incomplete rather than confirmed syntax errors.

## Semantic graph

`eve.core.load` walks parsed items in source order:

1. Register each function or record and assign a stable identity.
2. Apply each isolated edit or batch as a structural transaction against entities already declared.
3. After the file is read, validate those transactions in order, with later declarations available for forward references.
4. Resolve names on the resulting bodies and infer types for that revision.

Holes live in a separate namespace from values. A hole keeps its identity until it is resolved. Replacing a return expression does not change the owning function identity. Renaming a record field keeps the field identity.

The graph stores symbols, function entities, record and field identities, holes, dependency edges, reverse lookups, lineage identity, confirmed-state identity, and revision-bound node identifiers. `graph.nodes` is rebuilt on each stamp from live stable identities and the current AST. Each successful isolated edit or successful batch increments the revision counter and allocates a new confirmed `state_id`. Copies of the same confirmed state keep that identity. A failed edit leaves the previous in-memory revision unchanged.

`resolve` with a block splices those statements in place of the hole, including a hole nested in `if`, `while`, or `for`. `resolve name = expr` is rejected for a block hole.

## Structural edits

Edits copy the graph, mutate resolved nodes, and publish only after the candidate succeeds.

- `replace f.return` rewrites the unique return expression.
- `replace f.name` rewrites a unique call or collection method and keeps a method receiver.
- `replace f.name.args[i]` rewrites one written argument.
- `replace f.name.args.p` rewrites the argument bound to parameter `p`, even if it was passed by position, and may add a missing named argument.
- `insert f.before(x)` / `insert f.after(x)` splice a block beside the unique defining assignment of local `x`.
- `rename R.old -> new` updates the field and every resolved reference bound to that field.
- `begin` / `commit` applies the enclosed edits as one revision.

Zero or several matches are rejected. Ambiguous diagnostics include candidate node identifiers for the current confirmed state. Those identifiers are not written to consolidated source.

`extend` and `remove` remain unimplemented in 5A.

## Transactions

An isolated edit is an implicit transaction, both in a source file and in the in-memory API. `begin_transaction` copies the committed graph into a private candidate bound to that program lineage, base revision, and confirmed `state_id`. Operations apply in order. A structural failure discards the candidate. Commit rechecks lineage, base revision, and exact base state, validates the final semantic state of modified entities and dependents, then publishes a copy of the candidate graph as one new revision with a new `state_id`. Prepared snapshots keep the revision they cloned.

Source loading uses the same publication engine. Declarations are registered as they appear. Each isolated edit or batch is applied structurally, then validated after later declarations in the file are known so forward references remain legal. Recovery keeps the last valid checkpoint, registers later declarations, and does not replay every shorter prefix.

A stale, foreign, failed, abandoned, or already committed candidate cannot publish. A candidate from one divergent branch cannot publish onto a sibling state that happens to share the same revision number. Transient type errors inside a batch may be repaired by a later operation. Commit does not require unrelated functions to type-check. Confirmed revisions stay isolated from later candidate mutation.

If a submitted edit or transaction fails, the previous valid graph is kept for inspection, `failed_publication` is set, and `run` does not execute that older revision as a substitute. An independent invalid function in a program that loaded without a failed edit still uses reachable-only execution.

These checks are the in-memory publication invariants. Durable sessions reuse the same candidate engine and add the SQLite protocol below.

## Symbol resolution

After edits are applied, names are resolved against parameters, definitely assigned locals, declared functions, and builtins. Forward references are allowed. A call to a function that is still missing is recorded as a pending reference and diagnosed as `E03` for a complete file load.

A local created in only one branch of an `if`, only inside a `while`, or only as a `for` binding is not visible after that construct. A `for` binding cannot shadow a parameter or an already defined local.

Resolve and type diagnostics that belong to one function carry that function as `owner`. Parse errors, duplicate declarations, and failed edits have no owner and remain program-wide.

## Type inference

`eve.types.infer` assigns each function one monomorphic signature. Unannotated parameters start as unification variables. Operators, calls, fields, returns, collection operations, `for` bindings, and builtins constrain those variables. Recursive groups share signatures created before body checking.

A hole may leave constraints partial. A complete function whose uses do not determine a unique type reports `E24`. Empty lists need context unless an operation such as `sum` fixes the element type. `Bool` is not `Int`. There is no `Any` fallback. The function result type is an inference argument, not a hidden local, so a user name such as `__return__` remains an ordinary identifier.

`check` uses whole-program inference. `prepare` runs a fresh inference pass over the reachable closure only. An unrelated caller therefore cannot contaminate the signature used to execute `main`. `execute` does not infer types.

Rename uses the inferred receiver types of the current candidate so that only bound field references change.

## Execution snapshot

`prepare(program, entry)` first rejects a failed publication and program-wide integrity diagnostics. It then checks resolve errors and type errors in the reachable closure, and clones those function bodies. A later edit cannot mutate that snapshot. A hole or local error blocks execution only when it is reachable from the entry. Unreachable holes and unreachable local errors still fail `check`. A failed edit remains a publication failure even when its diagnostic belongs to an unreachable function.

`execute(executable, input, limits)` creates a fresh execution state. Nested calls get independent frames. Arguments are evaluated left to right, once. Named arguments bind by field or parameter name. `for` evaluates its iterable once and walks the captured list.

The interpreter does not reparse source, apply edits, or use Python `eval`/`exec`. Integer division uses floor semantics. `Bool` is not coerced to `Int`. Lists are homogeneous. `append` returns a new list. `sort` is stable. Negative indexes count from the end. Out-of-range access is `E26`. `min`, `max`, and `abs` accept only `Int`. `sum`, `any`, and `all` preserve the input list. Each element examined by those three aggregates consumes one execution step. `any` and `all` still stop at the first decisive element.

## Consolidation and export

`eve.core.consolidate` and `export_program` emit the current declarations in stable order, without edit history. Executable export rejects remaining holes, pending references, any diagnostic, and unpaired surrogates. Canonical expressions restore the precedence and associativity of specification §8.1, and strings are emitted as JSON so a consolidated file reloads to the same values. A second export after reload is byte-stable.

`eve export` is not a CLI command yet. Session export uses the same core function and writes only to a caller-chosen destination.

## Durable sessions

`eve.session.SessionStore` is the internal 5B API. It creates a session from source or from a file, reopens it after restart, reads the current or a historical revision, prepares a private candidate, publishes a patch, undoes the last confirmed revision, exports canonical source, and discards a session.

SQLite schema version 1 stores:

- `meta`: storage and language versions.
- `sessions`: identity, lineage, head revision, head `state_id`, source origin, content hash, and discarded flag.
- `discarded_sessions`: tombstones so a discarded identity cannot be recreated.
- `revisions`: parent, `state_id`, JSON graph, parse diagnostics, and change summary.
- `receipts`: `(session, op)` fingerprint and original result.

The stored graph is the confirmed Core snapshot. It keeps surviving function, record, field, and hole identities. It is not reconstructed from canonical source, and it is not a pickle. Reopening restores that JSON and reanalyzes. It does not replay the edit history.

`stamp_graph` rebuilds `graph.nodes` from surviving stable symbol identities and the current revision's AST nodes. Obsolete revision-bound selectors are not retained. Historical snapshots stay intact; restore reanalyzes and drops leftover obsolete entries from the live table without rewriting stored JSON.

In-memory `state_id` still identifies one confirmed semantic state. SQLite coordinates which confirmed state is the durable head, which receipts exist, and whether a process may publish. A prepared executable remains an isolated snapshot of one restored revision.

Publication follows specification §14.2. Metadata is validated first. Receipt and head are read together. The read transaction closes before candidate preparation. Graph serialization happens before `BEGIN IMMEDIATE`. The write transaction rechecks the receipt before treating a base as stale, then inserts the revision, updates the head only if it still matches the base, and stores the receipt in the same commit. `BUSY` is recoverable. `STALE_BASE`, `OP_MISMATCH`, `SOURCE_CHANGED`, and `SESSION_GONE` are not silent retries.

Undo writes a new revision with the previous program content, preserved surviving identities, and a fresh `state_id`. File sessions compare the original content hash before publishing. Two sessions, including two worktrees with the same relative path, keep independent heads and private candidates.

Export refuses the original source, filesystem aliases of that source, the active database, and SQLite WAL/SHM/journal sidecars. A successful export writes a temporary file in the destination directory and replaces the destination only after that write succeeds. Discard requires `session`, `base`, and `op`. A confirmed receipt cannot be replayed after the session is discarded.

A failed publication persists the rejected-operation diagnostics with the rolled-back graph. Restore regenerates diagnostics that belong to that graph and merges the stored failure diagnostics. Executable export rejects `failed_publication` even if the diagnostic list is empty.

## Diagnostics

| Code | Meaning |
|---|---|
| E01 | Syntax, indentation, or invalid string error |
| E02 | Duplicate declaration, field collision, or illegal loop shadowing |
| E03 | Undefined name, function, record, or type |
| E05 | Arity or argument binding error |
| E06 | Function used as a value |
| E10 | Missing `main` for `run` |
| E11 | Unresolved hole |
| E12 | Type error |
| E14 | Edit parsed but not implemented in this milestone |
| E15 | Unknown or already resolved hole |
| STALE_BASE | Candidate base revision is no longer current |
| OP_MISMATCH | Operation identity reused with a different request |
| SOURCE_CHANGED | File-backed session origin changed on disk |
| SESSION_GONE | Session missing or discarded |
| BUSY | SQLite contention after a bounded wait |
| INVALID_REQUEST | Session mutation missing session, base, or op |
| E16 | Edit target missing or invalid replacement, foreign candidate, or consumed candidate |
| E17 | Ambiguous edit target |
| E18 | Edit target not declared yet |
| E19 | Block hole resolved with an expression |
| E20 | Division by zero |
| E21 | Step limit |
| E22 | Depth limit |
| E23 | Missing return |
| E24 | Type cannot be inferred |
| E25 | Invalid field access |
| E26 | Index out of range |
| E27 | Implicit field used outside filter, map, or sort |
| U01 | Parsed construct not executable in this milestone |

## CLI

`eve run FILE` reads the file from disk, applies its edits, prepares `main` from the reachable closure, and prints the JSON result.  
`eve check FILE` analyzes the complete program without executing.  
`eve build` exits 2 and reports that compilation is reserved.

The core session API and SQLite store exist. JSON-RPC, context views, `eve export`, `eve patch`, and `eve undo` are not CLI commands yet. `eve run` and `eve check` still read the file from disk and do not open a session database.

## Future backend boundary

A later compiler can consume the same prepared snapshot. Function identity, resolved calls, inferred signatures, and revision numbers are already recorded. Durable publication stores the same confirmed graph that 5A already validates. No compilation cache exists in this revision.

Source loading still registers later declarations at every structural checkpoint. That suffix scan is quadratic in the number of edits and is recorded as technical debt. Session reopen and publication restore one stored revision instead of replaying that load.
