# 001 — Custom lexer with Lark parser

## Problem

eve is indentation-sensitive, needs exact spans, must distinguish incomplete input from syntax errors, and must keep later valid declarations after a local parse failure. Lark's default indenter does not match the specification's continuation rule for a later line that starts with `.`.

## Decision

Tokenize with a dedicated lexer that emits `NL`, `INDENT`, and `DEDENT`, then parse that stream with Lark using the specification grammar.

## Alternatives considered

- Lark `Indenter` only: simpler, but weak control over continuation, tabs, recovery, and incomplete fragments.
- Fully hand-written parser: more control, but the specification asks for Lark unless a limitation is demonstrated.

## Consequences

The grammar stays close to §8.1. Recovery and source maps live in the lexer/parser boundary. Later milestones can reuse the same AST.
