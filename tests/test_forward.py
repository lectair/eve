import json
import subprocess
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

def run_eve(tmp_path: Path, source: str):
    path = tmp_path / "main.eve"
    path.write_text(source, encoding="utf-8")
    result = subprocess.run(
        ["eve", "run", str(path)], cwd=tmp_path,
        text=True, capture_output=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)

def program(name, a, b, replace):
    text = (
        f"fn main()\n    return {name}({a}, {b})\n\n"
        f"fn {name}(a, b)\n    ?formula\n\n"
        "resolve formula\n    return a + b\n"
    )
    if replace:
        text += f"\nreplace {name}.return = a * b\n"
    return text

class Forward(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_a01_add(self):
        self.assertEqual(run_eve(self.root, program("calculate", 6, 4, False)), 10)

    def test_a01_replace(self):
        self.assertEqual(run_eve(self.root, program("calculate", 6, 4, True)), 24)

    def test_a02_add(self):
        self.assertEqual(run_eve(self.root, program("combine", 7, 3, False)), 10)

    def test_a02_replace(self):
        self.assertEqual(run_eve(self.root, program("combine", 7, 3, True)), 21)

    def test_a03_clean(self):
        source = "fn main()\n    return calculate(6, 4)\n\nfn calculate(a, b)\n    return a * b\n"
        self.assertEqual(run_eve(self.root, source), 24)
