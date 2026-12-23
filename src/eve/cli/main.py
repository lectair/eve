from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from eve.api import check_file, run_file
from eve.diagnostics.diagnostic import Diagnostic

RESERVED = {
    "build": "eve build is reserved for future compilation support",
    "new": "eve new is reserved",
    "init": "eve init is reserved",
}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in RESERVED:
        _write_err(RESERVED[argv[0]])
        return 2

    parser = argparse.ArgumentParser(prog="eve", add_help=True)
    sub = parser.add_subparsers(dest="command")

    run_parser = sub.add_parser("run", help="execute a portable .eve file")
    run_parser.add_argument("file")
    run_parser.add_argument("--json", action="store_true")

    check_parser = sub.add_parser("check", help="validate a portable .eve file without executing")
    check_parser.add_argument("file")
    check_parser.add_argument("--json", action="store_true")

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code not in (0, None) else 0

    if args.command is None:
        parser.print_help(sys.stderr)
        return 2

    path = Path(args.file)
    if not path.is_file():
        return _fail_tool(args, f"file not found: {args.file}")

    try:
        if args.command == "check":
            result = check_file(path)
            return _emit_check(args, result.ok, result.diagnostics)
        result = run_file(path)
        return _emit_run(args, result.ok, result.value, result.diagnostics)
    except OSError as exc:
        return _fail_tool(args, str(exc))


def _emit_run(args: argparse.Namespace, ok: bool, value: object, diagnostics: list[Diagnostic]) -> int:
    if args.json:
        payload = {
            "ok": ok,
            "revision": None,
            "result": value if ok else None,
            "diagnostics": [d.to_dict() for d in diagnostics],
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return 0 if ok else 1
    if ok:
        sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
        return 0
    for diagnostic in diagnostics:
        _write_err(diagnostic.format())
    return 1


def _emit_check(args: argparse.Namespace, ok: bool, diagnostics: list[Diagnostic]) -> int:
    if args.json:
        payload = {
            "ok": ok,
            "revision": None,
            "result": None,
            "diagnostics": [d.to_dict() for d in diagnostics],
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return 0 if ok else 1
    if ok:
        return 0
    for diagnostic in diagnostics:
        _write_err(diagnostic.format())
    return 1


def _fail_tool(args: argparse.Namespace, message: str) -> int:
    if getattr(args, "json", False):
        payload = {
            "ok": False,
            "revision": None,
            "result": None,
            "diagnostics": [{"code": "E00", "message": message}],
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    else:
        _write_err(message)
    return 2


def _write_err(message: str) -> None:
    sys.stderr.write(message + "\n")
