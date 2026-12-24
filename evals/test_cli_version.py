"""`intent --version` 答得出装的是哪一版，别逼人去翻包元数据。"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"


class CliVersionTest(unittest.TestCase):
    def test_version_flag_prints_number(self) -> None:
        done = subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), "--version"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(done.stdout.strip(), r"^intent-memory \d+\.\d+\.\d+$")

    def test_version_flag_needs_no_subcommand(self) -> None:
        done = subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), "--version"],
            capture_output=True,
            text=True,
        )
        self.assertNotIn("required", done.stderr.lower())
        self.assertTrue(re.search(r"\d+\.\d+\.\d+", done.stdout))


if __name__ == "__main__":
    unittest.main()
