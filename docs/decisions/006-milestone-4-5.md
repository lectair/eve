# 006 — Milestone 4.5: for-in, scalar builtins, aggregations, and reachable execution

## Problem

After milestone 4, independent use of eve showed two concrete costs. Walking a list required indexes, lengths, and manual increments. A type error or incompatible call in a function that `main` never reaches blocked `eve run`. Both problems waste tokens and prevent independent agents from leaving unfinished work beside a valid entry point.

## Decision

Add `for name in expr` as the list iteration form. The iterable is evaluated once, the binding is local to the loop, and shadowing an existing local or parameter is rejected.

Add only `min`, `max`, `abs`, `sum`, `any`, and `all`. Builtins are ordinary names, not reserved keywords. A user function with the same name wins. Locals do not become callable builtins.

Keep one monomorphic signature per function, but compute that signature on the set of functions being validated. `check` infers the whole program. `prepare` infers only the reachable closure of the requested entry. Global integrity errors and invalid structural edits still block both commands. `execute` still does not infer types.

## Alternatives considered

- Keep `while` as the only loop: rejected; the independent evaluation showed avoidable generation cost.
- Filter diagnostics after a whole-program inference pass: rejected; an unrelated caller can already have contaminated a shared signature.
- Make functions polymorphic: rejected; v0.1 keeps one signature per function.
- Reserve `min`, `max`, and `abs`: rejected; existing programs may already use those names.

## Consequences

`eve run` can execute a valid `main` while `eve check` still reports independent errors. Later incremental analysis can reuse the same reachable-closure boundary. Milestone 5 remains responsible for transactions, insert, rename, and persistence.
