"""The demo store README quotes numbers; those numbers have to still be the engine's.

0.7.18 lowered the duplicate floor from 0.25 to 0.20 and the demo notes kept the
old paragraph, which said a near-miss sentence returns `candidates: []` — it
returns a hit now, and a contributor calibrating a preset on 0.25 aims at a line
the code no longer uses. Each claim the notes make is replayed here against the
bundled store, and the literal sentence the notes tell a reader to paste has to
appear in them, so prose and code cannot drift apart again.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import intent  # noqa: E402  (path set above)

STORE = ROOT / "scripts" / "demo-store"
PROJECT = "demo-orders"
PROPOSAL = json.loads((ROOT / "examples" / "demo-store" / "proposal.json").read_text(encoding="utf-8"))
DEMO_NOTES = [
    ROOT / "examples" / "demo-store" / "README.md",
    ROOT / "scripts" / "demo-store" / "README.md",
]
CONTRIBUTING = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")

HIT_SENTENCE = "把接口超时从 5 秒调到 30 秒"
PARAPHRASE = "把夜间对账任务的接口超时从 60 秒提到 120 秒"
SILENT = "夜间对账跑两分钟也行"


def assess(statement: str) -> dict:
    state = intent.load_state(STORE)
    events = intent.read_events(STORE, state)
    proposal = {
        "kind": "project-decision",
        "operation": "upsert",
        "scope": "project",
        "project_id": PROJECT,
        "statement": statement,
        "source": {"type": "explicit_user", "reference": "demo notes", "quote": statement},
    }
    return intent.assess_feedback(state, events, proposal, 3)


class DemoStoreNotesTest(unittest.TestCase):
    def test_the_documented_hit_still_scores_0_267(self) -> None:
        state = intent.load_state(STORE)
        result = intent.assess_feedback(state, intent.read_events(STORE, state), PROPOSAL, 3)
        self.assertEqual(result["next_action"], "review_existing")
        top = result["candidates"][0]
        self.assertEqual(top["statement"], "接口超时不能超过 8 秒")
        self.assertEqual(top["similarity"], 0.267, "README 说这条是 0.267")
        self.assertEqual(
            top["exclusions"], ["离线批处理任务不受此限制，那类请求要跑几分钟"], "例外得一并带出来"
        )
        for path in DEMO_NOTES:
            self.assertIn("0.267", path.read_text(encoding="utf-8"), f"{path} 得写对数字")

    def test_the_paraphrase_hits_at_0_20_not_0_25(self) -> None:
        result = assess(PARAPHRASE)
        self.assertEqual(result["next_action"], "review_existing", "0.20 之后这句话不再静默")
        top = result["candidates"][0]
        self.assertEqual(top["similarity"], 0.182)
        self.assertEqual(top["query_coverage"], 0.235, "过线靠的是覆盖率那条，不是相似度")
        for path in DEMO_NOTES:
            text = path.read_text(encoding="utf-8")
            self.assertIn("0.182", text, f"{path} 得写对数字")
            self.assertIn("0.235", text, f"{path} 得写对数字")
            self.assertNotIn("两条线（`similarity ≥ 0.25`", text, "旧的两条线已经被放宽了")

    def test_the_sentence_offered_for_silence_is_still_silent(self) -> None:
        result = assess(SILENT)
        self.assertEqual(result["next_action"], "record_new_evidence")
        self.assertEqual(result["candidates"], [])
        for path in DEMO_NOTES:
            text = path.read_text(encoding="utf-8")
            self.assertIn(SILENT, text, "说明里推荐的安静例句必须真的是这句，测试跑的就是它")
            self.assertNotIn(
                "`candidates: []`。不是被例外挡掉的", text, "旧说法（0.25 时代）不能再留在这份说明里"
            )

    def test_contributing_names_the_floor_the_code_uses(self) -> None:
        self.assertIn("覆盖率 ≥ 0.20", CONTRIBUTING, "CONTRIBUTING 教人按 0.20 拟任务")
        self.assertNotIn(
            "相似度 ≥ 0.25，或（重合词 ≥ 2 且覆盖率 ≥ 0.25）",
            CONTRIBUTING,
            "0.25 是 import scan 的线，不是 assess 的线",
        )
        # 两条线的行为就在这里钉住：assess 用 relaxed，import scan 用默认的 0.25。
        near = {"similarity": 0.182, "overlap": 2, "coverage": 0.235, "spelling": 0.0}
        self.assertTrue(intent.looks_duplicate(near, relaxed=True), "0.182/0.235 在 0.20 线下算命中")
        self.assertFalse(intent.looks_duplicate(near), "同一条分数在 0.25 线下不算命中")


if __name__ == "__main__":
    unittest.main()
