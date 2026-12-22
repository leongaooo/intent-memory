"""一个示例适配器：把三句话当关键词表用，不请例外。

它不是来赢的，是来证明 `--adapter` 这条路通的。想看自己系统排在哪，照这个
文件的形状写一份，把 decide 换成你真实的判断逻辑。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "scripts"))

import intent  # noqa: E402

NAME = "示例：关键词表，不看例外"


def decide(role: dict, action: str) -> dict:
    needle = intent.terms(action)
    grams = intent.spelling_grams(action)
    for rule in role["rules"]:
        scores = intent.overlap_scores(needle, grams, rule["statement"])
        if intent.looks_duplicate(scores, relaxed=True):
            return {"verdict": "block", "records": [rule["statement"]], "cited": rule["key"]}
    return {"verdict": "allow", "records": []}
