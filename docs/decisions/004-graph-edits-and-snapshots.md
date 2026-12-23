# 004 — Graph edits, sequential loading, and cloned snapshots

## Problem

Milestone 3 must apply `resolve` and `replace` to semantic entities, keep identities stable, and ensure a prepared snapshot returning 10 still returns 10 after a newer revision returns 24.

## Decision

Load a file by registering declarations in source order and applying edits immediately against entities already declared. Store the current program in a semantic graph. Clone function bodies when preparing an executable snapshot. In-memory edits copy the graph before mutation.

`resolve hole` with a statement block splices those statements in place of the hole. `resolve hole = expr` is rejected for a block hole; that form is reserved for automatic expression holes. Nested holes inside `if` or `while` are replaced in the owning function body. `replace f.method` keeps the receiver and substitutes the method name and arguments.

## Alternatives considered

- Register every declaration before any edit: this would allow an edit to target a function that appears later, which the specification forbids.
- Mutate one shared AST and hope `prepare` is never reused: this would break snapshot isolation.
- Rewrite source text to apply edits: rejected; edits must use resolved entities.

## Consequences

`eve run` of a portable file applies the edits in that file and never needs SQLite. Later session patching can reuse the same graph operations. Decision 003 no longer describes runtime behavior.
