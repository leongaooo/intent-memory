"""库文件读不了时，验收的「下一步」要能真走得通。

旧行为：库那行一律劝 `intent init --root <root>`。可 state.json 已存在但读不了时，
init 会以同一个解析错误失败（exit 1，且不覆盖文件）——下一步等于死路。
新行为：先说清是哪个文件、坏在第几行，再给「修 / 备份后重建」的退路。
"""

import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import intent  # noqa: E402


class CorruptStoreNextTest(unittest.TestCase):
    def make_root(self, content: str | None) -> Path:
        directory = tempfile.mkdtemp()
        root = Path(directory)
        (root / "data").mkdir(parents=True, exist_ok=True)
        if content is not None:
            (root / "data" / "state.json").write_text(content, encoding="utf-8")
        return root

    def test_broken_json_points_at_file_and_line(self):
        root = self.make_root('{ "revision": 3, ')
        report = intent.integration_report(root, str(root))
        row = report["rows"][0]
        self.assertFalse(row["ok"])
        # 路径按平台分隔符呈现（Windows 是反斜杠），断言里统一成正斜杠再比
        detail = row["detail"].replace("\\", "/")
        self.assertIn("data/state.json", detail)
        self.assertIn(str(root).replace("\\", "/"), detail)
        self.assertTrue(row["next"].startswith("先修"), row["next"])
        self.assertIn("第 1 行第 18 列", row["next"])
        self.assertIn("备份", row["next"])
        self.assertTrue(report["verdict"].startswith("不可用：库"))

    def test_json_shape_error_gets_same_treatment(self):
        root = self.make_root("[]")
        report = intent.integration_report(root, str(root))
        row = report["rows"][0]
        self.assertFalse(row["ok"])
        self.assertTrue(row["next"].startswith("先修"), row["next"])

    def test_missing_state_file_still_recommends_init(self):
        root = self.make_root(None)
        report = intent.integration_report(root, str(root))
        row = report["rows"][0]
        self.assertFalse(row["ok"])
        self.assertIn(f"intent init --root {root}", row["next"])


if __name__ == "__main__":
    unittest.main()
