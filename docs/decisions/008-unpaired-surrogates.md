# 008 — Reject unpaired Unicode surrogates in strings

## Problem

JSON decoding accepts escaped lone surrogates such as `"\ud800"`. Those values are not Unicode scalar values and cannot be encoded as UTF-8. A program containing such a string could load, check, and even execute, then fail later with `UnicodeEncodeError` during consolidation or host output.

## Decision

Decode string literals with the existing JSON path, then reject any decoded value that still contains a surrogate code point. Python's `json.loads` already combines valid surrogate pairs into a single scalar, so a remaining surrogate is unpaired.

Report the failure as `E01` with the string span. Recover later top-level declarations. Do not place the invalid value in executable or exportable program state. Keep ordinary Unicode, JSON escapes, and valid pairs.

Consolidation also refuses a surrogate if one is injected after parsing.

## Alternatives considered

- Accept the value and replace it during export: rejected; the program would already have entered executable state.
- Ban all `\u` escapes: rejected; valid pairs and BMP escapes are ordinary JSON strings.

## Consequences

Portable `.eve` files remain UTF-8. Round-trip tests for emoji and escapes stay valid. Decision 007 still owns precedence and JSON escaping of valid strings.
