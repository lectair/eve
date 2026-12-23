# Implicit element expressions

**Status: non-normative proposal.** This note does not change `docs/eve-spec-v0.1.md`, the grammar, or the implementation. Milestone 5 remains the next authorized language work.

## Problem

Revision 6 already lets record pipelines stay short:

```eve
users.filter(.active).map(.score)
```

The same language still forces an explicit loop when the element is a primitive, a nested list, or a computed value:

```eve
fn balance(rows:Int[][])
    totals = []
    for row in rows
        totals = totals.append(row.sum())
    return totals
```

Independent use asked whether one minimal generalization could cover cases such as `rows.map(it.sum())`, `values.filter(it > 0)`, and `xs.map(min(cap, abs(it)))`.

The current implicit selector `.field` is specified in §8.1. It binds only a record field of the innermost `filter`, `map`, or `sort` element. It cannot name the element itself, call a list method on that element, or take part in arithmetic.

## Alternatives

Only one new form should be considered. Overlapping syntaxes would raise primer cost and generation errors.

| Alternative | Sketch | Grammar change | Identifier clash |
|---|---|---|---|
| Keep v0.1 unchanged | explicit `for` plus `.field` | none | none |
| Contextual `it` | `rows.map(it.sum())` | none if `it` is a bound name in that context | `it` is a legal user name |
| Dedicated placeholder | `rows.map(_.sum())` or `$` | `_` is already a legal name; `$` needs lexer support | `_` clashes with user locals; `$` does not |
| Generalized dot | `rows.map(.sum())`, `values.filter(. > 0)`, `abs(.)` | required; bare `.` is not an expression today | low, but `.sum()` currently looks like a field |
| Short lambda | `rows.map(row => row.sum())` | required (`=>` or another binder) | binder can shadow |

`it` and `_` can reuse the current expression grammar if the resolver injects a contextual binding. Generalized dots and lambdas cannot.

## Evaluation criteria

The comparison uses the current implementation as the baseline. Proposed forms were counted as source text only; they were not executed.

### Token counts

Tokenizer: `tiktoken` `o200k_base`. Counts include the function signature and body, with a trailing newline. They are measured, not estimated.

| Workload | Current eve | `it` | generalized `.` | lambda | Python |
|---|---:|---:|---:|---:|---:|
| balance nested sums | 28 | 13 | 13 | 15 | 15 |
| clamp `min(cap, abs(x))` | 32 | 17 | 17 | 19 | 20 |
| alarm of groups | 26 | 16 | 16 | 18 | 15 |
| filter positives | 33 | 14 | 14 | 16 | 18 |
| increment | 29 | 14 | 14 | 16 | 16 |
| any positive via map/any | 27 | 17 | 17 | 19 | 17 |
| nested any/all | 32 | 18 | 18 | 20 | 17 |
| capture outer threshold | 34 | 15 | 15 | 17 | 19 |
| sum of abs | 30 | 15 | 15 | 17 | 16 |
| record filter/map | 17 | 17 | 17 | 21 | 17 |
| peak scan | 48 | 48 | 48 | 48 | 47 |
| count `>= 3` | 38 | 18 | 18 | 20 | 21 |
| nested clamp | 52 | 22 | 22 | 26 | 27 |
| **Total** | **426** | **244** | **244** | **272** | **265** |

`_` measured the same as `it` on the clamp, filter, and nested-clamp functions: 17, 14, and 22. A `$` placeholder measured 18 on clamp, one token more than `it`.

Python is idiomatic CPython, not a translation of eve syntax. Peak is a stateful scan: none of the collection shorthands help, which is why that row stays at 48.

On this set, `it` or a bare placeholder cuts 182 tokens versus current eve, about 43%. Lambdas save less and lose to current `.field` on record pipelines: `users.filter(.active).map(.score)` is 9 tokens, while `users.filter(user => user.active).map(user => user.score)` is 13. `it.active` is also 9, so `it` can match the existing record form without replacing it.

### Generation reliability

Models already emit `.field` in ranking-style code. A single contextual name such as `it` is easy to teach in one primer sentence. Lambdas need a binder, a chosen parameter name, and a second expression form. Generalized dots need several new shapes: `.sum()`, `. > 0`, `abs(.)`. Keeping the language unchanged is the most reliable option and the most expensive to write.

A likely generation error for `it` is using it outside `filter`/`map`/`sort`. That should be a localized diagnostic, analogous to current `E27`.

### Grammar ambiguity

- Current grammar already accepts `it` as `NAME`. Ambiguity is semantic, not syntactic: is `it` the element or a user local?
- `_` has the same issue and is a common throwaway name.
- Bare `.` is not an expression. `.sum()` would collide with the current field selector unless methods on the implicit element become legal.
- `=>` is unused today, so a lambda can be unambiguous if added alone.

### Nested collections and outer capture

Innermost binding, already used by `.field`, makes this legal if `it` is rebound per operation:

```eve
rows.map(it.map(min(cap, abs(it))))
```

The same rule makes this illegal or wrong:

```eve
rows.map(it.filter(it > it[0]))
```

A lambda can name both levels: `rows.map(row => row.filter(x => x > row[0]))`. Nested capture is the main advantage of lambdas, and it is also their extra cost. v0.1 can keep nested capture in explicit `for` loops.

### Type inference, diagnostics, edits, identities

A contextual element name can reuse the current implicit-element type. Inference already passes the element type into `filter`, `map`, and `sort` arguments. Diagnostics can say that `it` is unbound, instead of reporting a generic undefined name.

Structural edits still replace a unique call or return expression. `it` does not need a stable identity beyond the enclosing method node. Lambdas would add binder nodes and rename questions. Generalized dots would add new AST shapes.

### Implementation complexity and later analysis

`it` is the smallest implementation: resolve, infer, execute, and consolidate already understand names and postfix calls. The work is scoping, shadowing rules, and diagnostics.

Generalized dots need lexer/parser changes and a new meaning for `.` as a value. Lambdas need a new binder, scope, and consolidation form. Either is larger than contextual `it`.

Incremental analysis can treat the collection argument as a tiny nested scope, the same boundary already used for implicit fields.

### Performance, allocation, and short-circuit

`map` followed by `any` or `all` is attractive and expensive:

```eve
groups.map(it.all()).any()
values.map(it > 0).any()
```

Current eve can return from a `for` as soon as the answer is known. Python `any(all(group) for group in groups)` also short-circuits. `map(...).any()` first builds a full intermediate list, then scans it. If a later mapped expression can fail, the failure remains observable even after an earlier `true`. That is a semantic difference, not just a performance detail.

This investigation does not recommend adding predicate forms of `any`/`all` in the same change. If `it` is adopted later, the primer should keep the short-circuiting `for` form for searches.

`filter(it > 0)` still walks the whole list, matching current `filter(.active)`.

## Recommendation

Postpone any syntax change. Do not implement implicit elements before milestone 5, and do not revise the specification from this note.

If a later revision adopts one form, the smallest candidate is a contextual `it` inside `filter`, `map`, and `sort`, with existing `.field` kept as shorthand for `it.field`. Reasons:

- measured token cost matches the best abbreviated alternatives and beats current eve and the lambda sketch;
- current grammar can already parse the expressions;
- record pipelines stay valid;
- one primer rule is enough.

Reject adding lambdas, generalized dots, and `it` together. Reject `_` unless the language is willing to reserve a legal user identifier. Prefer explicit `for` when the algorithm needs outer capture, running state, or short-circuit search.

Until that later decision, keep writing the current loop and `.field` forms.
