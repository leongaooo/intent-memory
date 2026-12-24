"""首次运行提示：只在真人终端出现一次，绝不进管道输出。"""

from __future__ import annotations

import io
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import intent  # noqa: E402


class StarHintTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.marker = Path(self.tmp.name) / "nested" / "star-hint-shown"
        self._env = os.environ.pop("INTENT_NO_TIPS", None)

    def tearDown(self) -> None:
        self.tmp.cleanup()
        if self._env is not None:
            os.environ["INTENT_NO_TIPS"] = self._env
        else:
            os.environ.pop("INTENT_NO_TIPS", None)

    def test_piped_output_stays_clean(self) -> None:
        stream = io.StringIO()
        self.assertFalse(intent.star_hint(stream, self.marker, interactive=False))
        self.assertEqual(stream.getvalue(), "")
        self.assertFalse(self.marker.exists())

    def test_shows_once_then_remembers(self) -> None:
        first = io.StringIO()
        self.assertTrue(intent.star_hint(first, self.marker, interactive=True))
        self.assertIn("github.com/leongaooo/intent-memory", first.getvalue())
        self.assertTrue(self.marker.exists())

        second = io.StringIO()
        self.assertFalse(intent.star_hint(second, self.marker, interactive=True))
        self.assertEqual(second.getvalue(), "")

    def test_env_switch_disables(self) -> None:
        os.environ["INTENT_NO_TIPS"] = "1"
        stream = io.StringIO()
        self.assertFalse(intent.star_hint(stream, self.marker, interactive=True))
        self.assertEqual(stream.getvalue(), "")
        self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
