# 003 — Parse edits now, apply them in milestone 3

## Problem

The first demonstration file contains `?formula`, `resolve`, and `replace`. Milestone 1 must parse that file. Milestone 2 must execute the consolidated program. Applying edits is milestone 3.

## Decision

Parse holes and edit operations into the AST. If a file still contains edits, `check` and `run` fail with `E14` instead of ignoring the edits or applying them ad hoc. A reachable hole fails with `E11`.

## Alternatives considered

- Implement a temporary text rewrite for `resolve`/`replace`: rejected; edits must operate on semantic entities.
- Silently ignore edits and execute the unresolved body: rejected; that would hide the real program.

## Consequences

`examples/calculate.eve` is the milestone 2 executable example. `examples/forward.eve` is parseable evidence for milestone 1 and remains the first milestone 3 acceptance program.
