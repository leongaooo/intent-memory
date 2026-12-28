"""站点入口不能指向不存在的文件。

2026-12-28 把两张对照实验页从 `.md` 改成 `.html` 时，`sitemap.xml` 和
`llms.txt` 里的旧地址差点被留在原地——Pages 对不存在的路径返回 404，
而抓取端（IndexNow、AI 抓取器）只信这份清单，不看人点没点。

同时钉住 `llms.txt` 自己宣称的版本号：它是给机器读的门面，版本落后
比页面上的徽章落后更难发现。
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SITE = "https://leongaooo.github.io/intent-memory/"


def site_paths(text):
    """把文本里的站内地址抠出来，去掉结尾的标点与锚点。"""
    found = []
    for match in re.finditer(re.escape(SITE) + r"([^\s)\]\"'<>]*)", text):
        tail = match.group(1)
        tail = re.split(r"[#?]", tail, maxsplit=1)[0].rstrip(".,;:、）")
        found.append(tail)
    return found


def resolve(path):
    """站内路径落回仓库里的文件；站点根目录落回 index.html。"""
    if not path:
        return DOCS / "index.html"
    return DOCS / path


class SiteEntryPoints(unittest.TestCase):
    def test_sitemap_entries_exist_on_disk(self):
        entries = site_paths((DOCS / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertGreater(len(entries), 5, "sitemap 里的条目被解析丢了")
        missing = sorted({path for path in entries if not resolve(path).exists()})
        self.assertEqual(missing, [], f"sitemap 指向了不存在的文件：{missing}")

    def test_llms_txt_pages_exist_on_disk(self):
        entries = site_paths((DOCS / "llms.txt").read_text(encoding="utf-8"))
        self.assertGreater(len(entries), 5, "llms.txt 里的页面清单被解析丢了")
        missing = sorted({path for path in entries if not resolve(path).exists()})
        self.assertEqual(missing, [], f"llms.txt 指向了不存在的页面：{missing}")

    def test_facts_json_pages_exist_on_disk(self):
        facts = json.loads((DOCS / "facts.json").read_text(encoding="utf-8"))
        pages = facts["pages"]
        self.assertGreaterEqual(len(pages), 6, "facts.json 的页面清单被删漏了")
        missing = sorted(
            url for url in pages.values()
            if url.startswith(SITE) and not resolve(url[len(SITE):]).exists()
        )
        self.assertEqual(missing, [], f"facts.json 指向了不存在的页面：{missing}")

    def test_llms_txt_version_matches_version_json(self):
        version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
        line = re.search(r"^- Version: (\S+)$", (DOCS / "llms.txt").read_text(encoding="utf-8"), re.M)
        self.assertIsNotNone(line, "llms.txt 缺少 `- Version:` 行")
        self.assertEqual(line.group(1), version)

    def test_site_pages_do_not_link_local_markdown(self):
        """站内页面直接链 `.md` 时，Pages 会把源码当纯文本吐出来。"""
        offenders = []
        for page in sorted(DOCS.glob("*.html")):
            text = page.read_text(encoding="utf-8")
            for href in re.findall(r'href="(\./[^"]+\.md)"', text):
                offenders.append(f"{page.name} -> {href}")
        self.assertEqual(offenders, [], "站内链接要指向渲染后的页面：\n" + "\n".join(offenders))


if __name__ == "__main__":
    unittest.main()
