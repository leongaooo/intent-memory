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

    def test_a_missing_store_is_a_setup_state_not_a_failure(self):
        # The first run on a repo that never committed a store must not go red:
        # a red build there reads as "the gate is broken", not "there is nothing here".
        self.assertIn("next_action=no_store", ACTION)
        self.assertIn('"${INPUT_FAIL_ON:-review_existing}" = "strict"', ACTION)
        self.assertNotIn("Commit the store directory or point", ACTION)
        self.assertIn("strict also fails when the store is missing", ACTION)

    def test_the_gate_fails_on_a_collision_and_can_be_talked_out_of_it(self):
        self.assertIn('if [ "$next_action" = "review_existing" ]', ACTION)
        self.assertIn("exit 1", ACTION)
        self.assertIn('"${INPUT_FAIL_ON:-review_existing}" = "never"', ACTION)
        # the ephemeral python must come from the venv, never from a bare python3
        self.assertIn('"$PYBIN"', ACTION)

    def test_documented_refs_match_the_current_version(self):
        version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
        major = version.split(".")[0]
        seen_major = False
        for path in DOCS_WITH_REF:
            # @v1 is the moving pointer; @vX.Y.Z is a pin. Both may appear.
            for found in re.finditer(r"intent-memory@v(\d+)(?:\.(\d+)\.(\d+))?", path.read_text(encoding="utf-8")):
                if found.group(2) is None:
                    seen_major = True
                    self.assertEqual(found.group(1), major, f"{path.name} points at @v{found.group(1)}, repo is on {version}")
                else:
                    self.assertEqual(found.group(0).split("@v")[1], version,
                                     f"{path.name} pins {found.group(0)} but the repo is on {version}")
        self.assertTrue(seen_major, "at least one doc should teach the @v<major> form users copy")

    def test_the_release_job_moves_the_major_pointer(self):
        workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
        self.assertIn("Move the major version pointer", workflow)
        self.assertIn('MAJOR="v$(printf \'%s\' "$TAG" | sed -E \'s/^v([0-9]+).*/\\1/\')"', workflow)
        self.assertIn('git tag -f "$MAJOR" "${TAG}^{commit}"', workflow)
        self.assertIn('git push -f origin "refs/tags/$MAJOR"', workflow)

    def test_a_duplicate_upload_does_not_wedge_the_release(self):
        workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
        self.assertIn("pypi.org/pypi/intent-memory/$VER/json", workflow)
        self.assertIn("if: steps.onpypi.outputs.exists == 'false'", workflow)
        self.assertIn("needs: [build, publish]", workflow)
        self.assertIn("inputs.pointer_tag != ''", workflow)

    def test_the_pointer_can_be_exercised_without_cutting_a_release(self):
        workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
        self.assertIn("pointer_tag", workflow.split("jobs:")[0])
        self.assertIn('TAG="${{ inputs.pointer_tag || github.ref_name }}"', workflow)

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

    def test_a_release_tells_answer_engines_the_site_changed(self):
        workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
        self.assertIn("api.indexnow.org/indexnow", workflow)
        self.assertIn("<loc>", workflow, "URL 列表得从 sitemap 读，不手写")
        key = ROOT / "docs" / "1323324d0a40d2d9ced0cc317f05c233.txt"
        self.assertTrue(key.exists(), "IndexNow 的 key 文件就是凭证，得在站点上公开")
        self.assertRegex(key.read_text(encoding="utf-8").strip(), r"^[0-9a-f]{32}$")

    def test_version_files_agree(self):
        version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
        self.assertEqual(json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"], version)
        self.assertEqual(json.loads((ROOT / "server.json").read_text(encoding="utf-8"))["version"], version)

    def test_registry_package_points_at_the_version_being_published(self):
        """`server.json` 里有两个 version：整个 server 的和 pypi 包的。

        包那个从 0.7.13 起就没跟过版，一路停在 0.7.12，结果 registry 上
        latest 写着 0.7.34、装下来是 0.7.12。两边必须写的是同一版。
        """
        server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
        version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
        self.assertEqual(server["version"], version)
        self.assertEqual(
            [package["version"] for package in server["packages"]],
            [version] * len(server["packages"]),
            "pypi 包版本落后于 server 版本：registry 会按这个字段发安装单元",
        )


if __name__ == "__main__":
    unittest.main()
