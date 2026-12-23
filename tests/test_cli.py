import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


CONSOLIDATED = """\
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    return a * b
"""


def run_cli(args, cwd):
    return subprocess.run(
        [sys.executable, "-m", "eve", *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=10,
    )


def test_cli_run_prints_json_value_only():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "main.eve"
        path.write_text(CONSOLIDATED, encoding="utf-8")
        result = run_cli(["run", str(path)], cwd=root)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == 24
        assert result.stdout.strip() == "24"


def test_cli_check_succeeds_without_running():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "main.eve"
        path.write_text("fn main()\n    return 1 // 0\n", encoding="utf-8")
        result = run_cli(["check", str(path)], cwd=root)
        assert result.returncode == 0, result.stderr


def test_cli_run_missing_file_is_tool_error():
    with TemporaryDirectory() as tmp:
        result = run_cli(["run", "no-such.eve"], cwd=tmp)
        assert result.returncode == 2


def test_cli_build_is_reserved():
    with TemporaryDirectory() as tmp:
        result = run_cli(["build", "main.eve"], cwd=tmp)
        assert result.returncode == 2
        assert "reserved" in (result.stderr + result.stdout).lower()


def test_installed_eve_command_runs_example():
    result = subprocess.run(
        ["eve", "run", "examples/calculate.eve"],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "24"
