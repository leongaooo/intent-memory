"""Keep the composite action honest without pulling in a YAML parser.

The action is the part users copy verbatim into their own workflow, so the
checks here are about the contract: the marketplace metadata exists, every
input the script reads is declared, the failure path still fails, and the
`@vX.Y.Z` refs we teach in the docs point at the version this repo is on.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTION = (ROOT / "action.yml").read_text(encoding="utf-8")

DOCS_WITH_REF = [
    ROOT / "README.md",
    ROOT / "README.zh-CN.md",
    ROOT / "docs" / "action.md",
    ROOT / "examples" / "github" / "judgment-gate.yml",
]


def declared_inputs() -> set:
    block = ACTION.split("inputs:", 1)[1].split("\noutputs:", 1)[0]
    return set(re.findall(r"^  ([a-z-]+):", block, re.M))


class ActionManifestTest(unittest.TestCase):
    def test_marketplace_metadata(self):
        self.assertTrue(ACTION.startswith("name: intent-memory judgment gate"))
        for key in ("description:", "author:", "branding:", "icon:", "color:"):
            self.assertIn(key, ACTION)
        self.assertIn("using: composite", ACTION)

    def test_every_input_the_script_reads_is_declared(self):
        declared = declared_inputs()
        for needed in ("root", "input", "text", "project", "fail-on", "version", "python"):
            self.assertIn(needed, declared)
        used = set(re.findall(r"INPUT_([A-Z_]+)", ACTION))
        for raw in used:
            self.assertIn(raw.lower().replace("_", "-"), declared, raw)

    def test_outputs_are_wired_to_the_gate_step(self):
        for name in ("next-action", "candidates"):
            self.assertIn(f"  {name}:", ACTION)
        self.assertIn("steps.gate.outputs.next_action", ACTION)
        self.assertIn("steps.gate.outputs.candidates", ACTION)

    def test_the_gate_fails_on_a_collision_and_can_be_talked_out_of_it(self):
        self.assertIn('if [ "$next_action" = "review_existing" ]', ACTION)
        self.assertIn("exit 1", ACTION)
        self.assertIn('"${INPUT_FAIL_ON:-review_existing}" = "never"', ACTION)
        # the ephemeral python must come from the venv, never from a bare python3
        self.assertIn('"$PYBIN"', ACTION)

    def test_documented_refs_match_the_current_version(self):
        version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
        for path in DOCS_WITH_REF:
            refs = set(re.findall(r"intent-memory@v(\d+\.\d+\.\d+)", path.read_text(encoding="utf-8")))
            if not refs:
                continue
            self.assertEqual(refs, {version}, f"{path.name} teaches {sorted(refs)} but the repo is on {version}")

    def test_the_demo_root_takes_the_stores_project_id(self):
        """`root: demo` + `text:` must work without the caller naming a project.

        The demo store's only project is `demo-orders`; if the action kept the
        `default` project id, that two-input demo died with `Unknown project`
        instead of colliding with the “50 per page” rule.
        """
        store = json.loads((ROOT / "examples" / "demo-store" / "data" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(store.get("projects") or {}), ["demo-orders"])
        self.assertIn('get("projects")', ACTION, "`root: demo` must read the store's project id")
        self.assertIn('INPUT_PROJECT="', ACTION)
        # teaching `project:` inside the sixty-second demo makes it look required
        demo = (ROOT / "docs" / "action.md").read_text(encoding="utf-8").split("## 六十秒先试一次", 1)[1]
        self.assertNotIn("project:", demo.split("```", 2)[1])

    def test_run_blocks_keep_their_indentation(self):
        """A multi-line `python -c` inside `run: |` must not fall back to column 0.

        The runner validates action.yml as YAML before it runs anything; a
        continuation line at the block scalar's own indentation (or less)
        makes the whole action unloadable, with no hint about which line was
        meant. Catching it here costs nothing.
        """
        lines = ACTION.splitlines()
        for index, line in enumerate(lines):
            if line.strip() not in ("run: |", "run: |-"):
                continue
            indent = len(line) - len(line.lstrip())
            for sub in lines[index + 1 :]:
                if not sub.strip():
                    continue
                if len(sub) - len(sub.lstrip()) <= indent:
                    break
                self.assertGreater(
                    len(sub) - len(sub.lstrip()),
                    indent,
                    f"line after `{line.strip()}` dedents out of the block scalar: {sub!r}",
                )

    def test_version_files_agree(self):
        version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
        self.assertEqual(json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"], version)
        self.assertEqual(json.loads((ROOT / "server.json").read_text(encoding="utf-8"))["version"], version)


if __name__ == "__main__":
    unittest.main()
