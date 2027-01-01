"""整栏没给的时候，别把 Python 的类型名印在句子中间。

第 99 轮实测（真命令，`e1a045a` 干净树）：新用户照 `asset-use --example` 的意思手写一份
`--input`，少写几栏，`asset-use --input {}` 一句话里连印七次「（NoneType）」：

    「使用记录 id」不是合法 id：「（NoneType）」…
    「适用范围」(scope) 只有两种：…现在给的是「（NoneType）」…
    「证据」要给一列表（[] 里放文字，没有就先空着写 []），现在给的是 （NoneType）…

栏名、怎么补、能照抄的例子都在，只有「这一栏根本没出现」被印成了 Python 的类型名——
`NoneType` 不是 JSON 里的类型，人读到只能猜「是不是我写错了什么」。同一件事在
`record` 的 assessment 校验里也是：「这次是 str」「这次是 NoneType」，其中 `str`
干脆是半句英文。仓库里早有 `type_phrase()`（`intent.py`）与「（没给）」的说法
（来源类型那句就是「来源类型 （没给） 只有三种」），这一片只是没跟上。

这里钉两件事：① 没给的栏说「（没给）」，类型不对说中文类型；② 这些句子一个
Python 类型名都不许有。另留一组对照，证明「空列表 / 空串 / 写错成字符串」这三种
本来就说对了的话一个字没动。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "intent.py"

ASSET = {
    "id": "probe-asset",
    "kind": "module",
    "scope": "global",
    "status": "candidate",
    "statement": "日期显示走 date_api 那个入口",
    "conditions": ["当前日期接口已核对"],
    "exclusions": ["接口或空值约定变化时重新核验"],
    "keywords": ["日期"],
    "source": {"reference": "探针复盘", "quote": "日期显示别看文件名"},
    "evidence": [],
    "authoritative_ref": "src/date_api.py",
    "details": {"reuse_points": ["统一分钟精度"], "interface": "minute(v) -> str"},
}

EVENT = {
    "kind": "application",
    "operation": "upsert",
    "scope": "global",
    "statement": "照那条规矩做了一次",
    "reason": "验一下 assessment 的类型检查怎么说",
    "conditions": ["记一次应用"],
    "exclusions": ["不是应用结果就不带"],
    "source": {"type": "explicit_user", "reference": "探针", "quote": "探针"},
    "status": "active",
}

PYTHON_TYPE_WORDS = ("NoneType", "（list）", "（dict）", "（str）", "（bool）")


def run(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["INTENT_NO_TIPS"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        run(["init"], self.home, self.work)
        run(
            ["authorize", "--source", "本人", "--quote", "自己的账自己记"],
            self.home,
            self.work,
        )

    def save(self, payload: dict) -> subprocess.CompletedProcess:
        path = self.work / "asset.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return run(["asset-save", "--input", str(path)], self.home, self.work)

    def use(self, payload: dict) -> subprocess.CompletedProcess:
        path = self.work / "use.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return run(["asset-use", "--input", str(path)], self.home, self.work)

    def record(self, payload: dict) -> subprocess.CompletedProcess:
        path = self.work / "event.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return run(["record", "--input", str(path)], self.home, self.work)

    def asset(self, **changes) -> dict:
        payload = json.loads(json.dumps(ASSET))
        for key, value in changes.items():
            if value is _DROP:
                payload.pop(key, None)
            else:
                payload[key] = value
        return payload

    def message(self, result: subprocess.CompletedProcess) -> str:
        self.assertEqual(result.returncode, 1, "这些输入都该被拒，不该悄悄写进库")
        return result.stderr


class _Drop:
    def __repr__(self) -> str:  # pragma: no cover - 只为调试时可读
        return "<dropped>"


_DROP = _Drop()


class MissingFieldSaysNoOneGaveItTest(StoreCase):
    """整栏没给（或写成 null）→ 说「（没给）」，并继续点名是哪一栏。"""

    def test_empty_use_record_names_every_missing_field_without_python_words(self) -> None:
        message = self.message(self.use({}))
        self.assertGreaterEqual(
            message.count("（没给）"), 6, "七栏都没给，至少该有六处说「没给」"
        )
        for word in PYTHON_TYPE_WORDS:
            self.assertNotIn(word, message)
        self.assertIn("「使用记录 id」", message)
        self.assertIn("「适用范围」", message)
        self.assertIn("「真用了哪些资产」", message)
        self.assertIn("use-shelf-count", message, "得留一条能照抄的例子")

    def test_missing_asset_kind_says_nobody_gave_it(self) -> None:
        message = self.message(self.save(self.asset(kind=_DROP)))
        self.assertIn("「资产形态」", message)
        self.assertIn("（没给）", message)
        self.assertIn("module / pitfall / workflow", message)
        self.assertNotIn("NoneType", message)

    def test_missing_asset_status_says_nobody_gave_it(self) -> None:
        message = self.message(self.save(self.asset(status=_DROP)))
        self.assertIn("「状态」", message)
        self.assertIn("（没给）", message)
        self.assertIn("candidate", message)
        self.assertNotIn("NoneType", message)

    def test_missing_asset_id_says_nobody_gave_it(self) -> None:
        message = self.message(self.save(self.asset(id=None)))
        self.assertIn("「资产 id」不是合法 id：「（没给）」", message)
        self.assertNotIn("NoneType", message)

    def test_null_details_entry_says_nobody_gave_it(self) -> None:
        message = self.message(
            self.save(
                self.asset(details={"reuse_points": None, "interface": "minute(v) -> str"})
            )
        )
        self.assertIn("「可复用的点」要给一列表", message)
        self.assertIn("现在给的是 （没给）", message)
        self.assertNotIn("NoneType", message)

    def test_missing_details_block_says_nobody_gave_it(self) -> None:
        """对照：整块 details 没给时，本来就按 kind 点名列全，改完不许变。"""
        message = self.message(self.save(self.asset(details=_DROP)))
        self.assertIn("「details」要给一个对象，按 kind 填", message)
        self.assertIn("module 要 reuse_points + interface", message)
        self.assertIn("workflow 要 steps + acceptance", message)

    def test_assessment_written_as_text_says_text_not_str(self) -> None:
        event = dict(EVENT, assessment="这不是对象")
        message = self.message(self.record(event))
        self.assertIn("assessment 要写成对象", message)
        self.assertIn("这次是 文本", message)
        self.assertNotIn("这次是 str", message)

    def test_missing_assessment_list_says_empty_value_not_nonetype(self) -> None:
        event = dict(
            EVENT,
            assessment={"result": "unknown", "failure_stage": "none", "evidence": None},
        )
        message = self.message(self.record(event))
        self.assertIn("要写成列表", message)
        self.assertIn("这次是 空值", message)
        self.assertNotIn("NoneType", message)


class StillSaysWhatItAlwaysSaidTest(StoreCase):
    """对照：这三种本来就说得对，改完不许跟着变。"""

    def test_empty_list_is_still_called_an_empty_list(self) -> None:
        message = self.message(self.save(self.asset(exclusions=[])))
        self.assertIn("「什么情况下不适用」是空列表", message)

    def test_blank_statement_is_still_called_missing(self) -> None:
        message = self.message(self.save(self.asset(statement="   ")))
        self.assertIn("缺「一句话结论」这一栏：不能是空的", message)

    def test_string_instead_of_list_still_echoes_the_raw_text(self) -> None:
        message = self.message(self.save(self.asset(conditions="盘点货架")))
        self.assertIn("现在给的是 盘点货架", message)
        self.assertNotIn("（没给）", message)

    def test_unknown_asset_id_in_use_record_still_echoes_the_id(self) -> None:
        message = self.message(
            self.use(
                {
                    "id": "use-1",
                    "scope": "global",
                    "source": {"reference": "探针", "quote": "探针"},
                    "retrieved_asset_ids": ["no-such-asset"],
                    "used_asset_ids": ["no-such-asset"],
                    "result": "unknown",
                    "evidence": [],
                }
            )
        )
        self.assertIn("「no-such-asset」", message)
        self.assertNotIn("（没给）", message)


if __name__ == "__main__":
    unittest.main()
