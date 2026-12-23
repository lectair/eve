# 009 — In-memory transactions and structural edits

## Problem

Milestone 5A must let a model change a program with `begin`/`commit`, `insert`, argument `replace`, and `rename` without rewriting unrelated source. Failed edits must leave the previous revision, identities, and prepared snapshots intact. Persistence, sessions, and CLI patch commands remain later work.

## Decision

Keep one semantic engine. Parse edits into the existing AST, apply them to a copied graph, then re-resolve and re-infer. Isolated edits and `begin`/`commit` batches are atomic: a structural failure discards the candidate and keeps the committed revision.

Inside a batch, operations run in order. Transient type errors may exist between operations and may be repaired before commit. Commit publishes one new revision. It does not require the whole program to type-check, matching `check`/`run` isolation of independent functions.

`insert f.after(name)` and `insert f.before(name)` target the unique defining assignment of that local. Nested blocks keep the insertion in the anchor's scope. Several defining assignments are ambiguous. Insertion after an unconditional return is rejected.

`replace f.op.args[i]` rewrites the written argument. `replace f.op.args.name` binds by signature, including a positional argument, and may add a missing named argument. Collection methods keep positional argument edits only.

`rename Record.old -> new` keeps the field identity and rewrites resolved references: field access, implicit fields, and named constructor arguments. Homonymous fields on other records, locals, and string literals stay unchanged. A colliding field name rejects the edit.

Ambiguous selectors return candidate node identifiers bound to the current revision. Those identifiers are an internal edit API. Consolidated `.eve` text never stores them.

`export_program` emits canonical declarations and rejects holes, pending references, and remaining diagnostics. SQLite, undo, receipts, `extend`, and `remove` are not part of 5A. Publication lineage, stale-base checks, graph isolation, and final semantic validation are recorded in decision 010.

## Alternatives considered

- Textual search-and-replace for rename: rejected; homonyms and strings would change.
- Validate types after every operation inside a batch: rejected; the specification allows transient incompatibilities that a later operation repairs.
- Implement persistence in the same change: rejected; 5A only needs an in-memory candidate that later storage can publish.

## Consequences

A05–A07 can run against the core API. `eve export`, `eve patch`, sessions, and multi-process concurrency remain later milestones. Full reanalysis after publication is acceptable for 5A.
