# 002 — prepare / execute boundary

## Problem

Revision 5 requires the interpreter to be independent of later editing and persistence. Execution must use one resolved revision and keep invocation state isolated.

## Decision

Expose internal operations equivalent to:

```text
prepare(snapshot, entry) -> executable | diagnostics
execute(executable, input, limits) -> value | runtime_error
```

`prepare` selects reachable functions from a resolved program. `execute` walks those nodes with a fresh state, step limit, and depth limit.

## Alternatives considered

- Interpret source on every call: rejected; the interpreter must not reparse.
- Build a separate IR or VM now: rejected as premature for v0.1.

## Consequences

CLI, tests, and later JSON-RPC can share one engine. Milestone 3 can freeze a snapshot before edits are applied to a later revision. Future backends can be compared against this interpreter.
