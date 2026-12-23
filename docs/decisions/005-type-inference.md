# 005 — Monomorphic unification and revision-local type analysis

## Problem

Milestone 4 must infer types without forcing annotations the specification does not require, reject incompatible uses, and keep type analysis attached to one program revision.

## Decision

After names are resolved, `infer_program` walks the current graph and stores monomorphic signatures on that revision. Parameter types start as fresh unification variables unless annotated. Calls, operators, fields, returns, and collection operations add constraints. Recursive functions see each other's signatures before bodies are checked.

A hole may leave constraints partial. A function that still contains a hole, or that depends on one, is not forced to invent a complete signature. A complete function whose uses do not fix a unique type reports `E24` and asks for the smallest annotation. Empty lists need context. There is no `Any` fallback and no silent coercion.

`load_source` and `apply_source` both re-run whole-program inference on the revision they publish. After milestone 4.5, `prepare` infers only the reachable closure of the entry and then clones those bodies. A later edit cannot change types or values of an already prepared snapshot.

Block holes still require `resolve name` plus a statement block. `resolve name = expr` remains reserved for automatic expression holes.

## Alternatives considered

- Require annotations on every parameter: rejected; the specification asks inference to reduce generated code.
- Infer polymorphic signatures: rejected for v0.1; each function has one signature per program.
- Re-infer during `execute`: rejected; execution must not analyze source or apply edits.
- Treat `resolve hole = expr` as `return expr`: rejected; that form belongs to typed expression holes.

## Consequences

Fibonacci can omit `n:Int` because comparisons and arithmetic constrain it. Ranking still annotates `users:User[]` because the record type is part of the published signature in the specification example. Later incremental analysis can reuse the same signatures and invalidation boundaries.
