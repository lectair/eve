# eve

Write forward. Think freely.

eve is a programming language designed from first principles for machine intelligence. This repository contains the v0.1 reference implementation: parser, semantic core, interpreter, and CLI.

The authoritative specification is [`docs/eve-spec-v0.1.md`](docs/eve-spec-v0.1.md) (v0.1, Revision 6, 23 December 2026).

## Install

```sh
python -m pip install -e ".[dev]"
```

## Run

```sh
eve check examples/calculate.eve
eve run examples/calculate.eve
eve run examples/forward.eve
eve run examples/fibonacci.eve
eve run examples/ranking.eve
eve run examples/streak.eve
```

`eve run` prints the JSON value of `main` on stdout. Diagnostics go to stderr.

## Test

```sh
python -m pytest
```
