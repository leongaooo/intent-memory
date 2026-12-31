"""Boundary samples are accepted by PR, so their shape is enforced here.

One file per boundary, seven fields, no placeholders left in. A sample that
sneaks through with a blank exclusion is worse than no sample: it teaches the
next contributor the shape is optional.
"""

import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(HERE, os.pardir, "examples", "boundaries")
REQUIRED = ("decision", "condition", "exclusion", "reason", "quote", "author")
TEMPLATE_KEYS = ("decision", "condition", "exclusion", "reason", "quote", "source", "author")


def samples():
    names = sorted(name for name in os.listdir(SAMPLES)
                   if name.endswith(".json") and name != "TEMPLATE.json")
    return names


class BoundarySampleTest(unittest.TestCase):
    def test_template_shows_every_field(self):
        with open(os.path.join(SAMPLES, "TEMPLATE.json"), encoding="utf-8") as handle:
            template = json.load(handle)
        self.assertEqual(tuple(sorted(template)), tuple(sorted(TEMPLATE_KEYS)))

    def test_each_sample_fills_the_fields_that_matter(self):
        names = samples()
        self.assertGreaterEqual(len(names), 2, "keep at least the two real samples")
        for name in names:
            with open(os.path.join(SAMPLES, name), encoding="utf-8") as handle:
                sample = json.load(handle)
            for field in REQUIRED:
                value = sample.get(field)
                self.assertIsInstance(value, str, f"{name}: {field} missing")
                self.assertGreaterEqual(len(value.strip()), 6, f"{name}: {field} too thin")
            self.assertNotIn("填一条", sample["decision"], f"{name}: template text left in")
            self.assertNotIn("your-github-handle", sample["author"], f"{name}: placeholder author")
            self.assertNotIn("视情况", sample["exclusion"], f"{name}: vague exclusion")
            self.assertNotIn("一般情况下", sample["condition"], f"{name}: vague condition")

    def test_readme_explains_how_to_submit(self):
        with open(os.path.join(SAMPLES, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        for phrase in ("一个 PR 只加一个 JSON 文件", "note-rules-that-say-unless.html", "exclusion"):
            self.assertIn(phrase, readme, phrase)

    def test_a_sample_maps_onto_a_stored_judgment(self):
        """The README promises every sample becomes test material for `assess`.

        That promise is only true if the seven fields are exactly what the store
        holds once flattened. The two shipped samples are the demo store's own
        judgments, so the mapping is checked against real state, not asserted.
        """
        state_path = os.path.join(HERE, os.pardir, "examples", "demo-store", "data", "state.json")
        with open(state_path, encoding="utf-8") as handle:
            rules = json.load(handle)["rules"]
        by_statement = {rule["statement"]: rule for rule in rules}
        shipped = ("timeout-8s-offline-batch.json", "page-size-50-export.json")
        for name in shipped:
            with open(os.path.join(SAMPLES, name), encoding="utf-8") as handle:
                sample = json.load(handle)
            self.assertIn(sample["decision"], by_statement, f"{name} not in the demo store")
            rule = by_statement[sample["decision"]]
            self.assertIn(sample["condition"], rule["conditions"], name)
            self.assertIn(sample["exclusion"], rule["exclusions"], name)
            self.assertIn(sample["reason"], rule["reason"], name)
            self.assertEqual(sample["quote"], rule["source"]["quote"], name)


class BoundaryImportTest(unittest.TestCase):
    """A submitted sample must be one command away from changing a decision."""

    def setUp(self) -> None:
        import importlib.util
        import tempfile
        from pathlib import Path

        self.path = Path(os.path.dirname(HERE))
        spec = importlib.util.spec_from_file_location(
            "intent", os.path.join(self.path, "scripts", "intent.py")
        )
        self.intent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.intent)
        runs = os.path.join(HERE, "runs")
        os.makedirs(runs, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="boundary-import-", dir=runs)
        self.root = Path(self.temporary.name)
        self.intent.initialize(self.root)
        with open(self.root / "data/authorization.json", "wb") as handle:
            handle.write(json.dumps({"enabled": True, "source": "test", "quote": "按这个来"},
                                    ensure_ascii=False).encode("utf-8"))

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_a_sample_lands_in_the_store_with_its_exclusion(self):
        for name in samples():
            with open(os.path.join(SAMPLES, name), encoding="utf-8") as handle:
                sample = json.load(handle)
            outcome = self.intent.import_boundary(self.root, sample)
            self.assertEqual(outcome["statement"], sample["decision"], name)
            rules = self.intent.load_state(self.root)["rules"]
            stored = {rule["statement"]: rule for rule in rules}[sample["decision"]]
            self.assertEqual(stored["exclusions"], [sample["exclusion"]], name)
            self.assertEqual(stored["conditions"], [sample["condition"]], name)
            self.assertEqual(stored["source"]["quote"], sample["quote"], name)
            self.assertIn(sample["source"], stored["source"]["reference"], name)
            self.assertIn("intent gate --text", outcome["next"], name)

    def test_a_sample_without_an_exclusion_is_refused(self):
        with open(os.path.join(SAMPLES, "timeout-8s-offline-batch.json"), encoding="utf-8") as handle:
            sample = json.load(handle)
        sample["exclusion"] = "   "
        with self.assertRaises(ValueError):
            self.intent.import_boundary(self.root, sample)

    def test_the_refusal_names_the_missing_field_in_chinese(self):
        """拒收要说清缺哪一项、中文叫什么、去哪看字段说明，而不是一句英文键名。"""
        sample = {
            "decision": "接口超时不超过 8 秒",
            "condition": "下单链路的同步 HTTP 接口",
            "exclusion": "   ",
            "reason": "",
        }
        with self.assertRaises(ValueError) as caught:
            self.intent.import_boundary(self.root, sample)
        message = str(caught.exception)
        for expected in ("例外", "exclusion", "理由", "reason", "examples/boundaries"):
            self.assertIn(expected, message)
        self.assertNotIn("Missing non-empty text", message)

    def test_a_single_missing_field_is_named_alone(self):
        with open(os.path.join(SAMPLES, "page-size-50-export.json"), encoding="utf-8") as handle:
            sample = json.load(handle)
        sample["reason"] = None
        with self.assertRaises(ValueError) as caught:
            self.intent.import_boundary(self.root, sample)
        message = str(caught.exception)
        self.assertIn("理由", message)
        self.assertNotIn("（exclusion）", message)


if __name__ == "__main__":
    unittest.main()
