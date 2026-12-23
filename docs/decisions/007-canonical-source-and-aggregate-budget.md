# 007 — Canonical source, user identifiers, and aggregate budgets

## Problem

Independent evaluation of milestone 4.5 found four correctness gaps:

1. Consolidation emitted binary and unary expressions without restoring the grouping required by §8.1. After `replace batches.return = (n + 49) // 50`, reload executed `n + 49 // 50` and changed `[0, 1, 2]` into `[0, 50, 51]`.
2. String consolidation escaped only `\` and `"`. Newlines, tabs, and other control characters made the consolidated file unloadable.
3. Inference stored the function result type in `env["__return__"]`. That name is a legal user identifier, so a local or parameter named `__return__` collided with the hidden slot.
4. `sum`, `any`, and `all` walked a list without charging the execution step budget for each examined element.

The same consolidation defect also affected compact functions, nested comparisons, unary grouping, and any later reload of a structurally edited expression.

## Decision

Emit canonical source from the resolved tree using the precedence and associativity of §8.1. Parenthesize a child when reparsing would otherwise change the tree. Comparisons do not chain. Arithmetic is left-associative. Postfix receivers keep the grouping they need.

Encode strings with JSON, matching the parser's `json.loads` path. Keep UTF-8 text and escape control characters.

Pass the function result type through inference as an explicit argument. Do not reserve any user identifier for that purpose.

Charge one execution step for each element examined by `sum`, `any`, and `all`. Keep the existing short-circuit of `any` and `all`: later elements are neither examined nor charged. An empty list charges no element steps.

These rules restore deterministic reload. They do not change the observable values of already valid unconsolidated programs, except that a previously unbounded aggregate walk can now exhaust `max_steps`.

## Alternatives considered

- Always emit fully parenthesized expressions: rejected; canonical source would become noisier without improving reload.
- Escape strings by hand: rejected; the parser already accepts JSON strings, and a partial escaper missed control characters.
- Keep `__return__` and forbid that user name: rejected; §8.1 allows `_` identifiers, and a hidden reserved local is unnecessary.
- Leave aggregate walks unmetered: rejected; §8.3 requires an explicit step limit, and a long `sum` could otherwise ignore that limit.

## Consequences

`execute(original) == execute(reload(consolidate(program)))` for valid completed programs, and a second consolidation after reload is byte-stable. User programs may use `__return__` and other underscore names. `take`, `append`, and `len` still charge only the surrounding expression steps; that remaining budget detail is recorded as a limitation, not as a silent semantic change.

Milestone 5 remains the next language milestone. This decision does not add syntax.
