"""能力资产的纯规划与有预算检索，不拥有个人偏好或工程规范的权威。

调用方负责授权、独占锁、项目解析和原子写入；此模块不执行资产描述的
命令或流程。证据引用只做结构检查，真实性、适用性和提升范围仍须人工核验。
"""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import re


KINDS = {"module", "pitfall", "workflow"}
STATUSES = {"candidate", "active", "retired"}
DETAILS = {
    "module": {"reuse_points": list, "interface": str},
    "pitfall": {"triggers": list, "prechecks": list, "recovery": str},
    "workflow": {"steps": list, "acceptance": list},
}



FIELD_HELP = {
    "asset.id": ("资产 id", "小写字母、数字和连字符，例：shelf-count"),
    "use.id": ("使用记录 id", "小写字母、数字和连字符，例：use-shelf-count"),
    "id": ("id", "小写字母、数字和连字符"),
    "project_id": (
        "项目 id",
        "必须是已经登记过的项目 id（登记用 intent project），例：shop",
    ),
    "source": (
        "原话出处",
        "一个对象，reference 写这句话从哪来，quote 写本人当时那句原话",
    ),
    "reference": ("原话出处", "这句话从哪来，例：2026-12-29 盘货复盘"),
    "quote": ("本人原话", "他当时说的那一句，照抄，别改写"),
    "statement": (
        "一句话结论",
        "一句能当要求读的话，例：盘货时 shelf 计数差一位，要按层回数",
    ),
    "authoritative_ref": (
        "以哪份文件为准",
        "仓库里的路径，例：src/order-columns.ts",
    ),
    "conditions": ("什么情况下适用", "一条一句，例：盘点货架"),
    "exclusions": ("什么情况下不适用", "一条一句，例：小件混放时先分清再数"),
    "keywords": ("检索关键词", "别人会拿来搜的词，例：盘货、货架"),
    "evidence": ("证据", "能回看的东西，例：2026-12-29 盘货差一位的复盘"),
    "recorded_at": ("记录时间", "这一栏由工具自己填（ISO 时间），别手写"),
    "history.recorded_at": ("历史记录时间", "这一栏由工具自己填（ISO 时间），别手写"),
    "retrieved_asset_ids": ("挑了哪些资产", "资产 id 的列表，例：shelf-count"),
    "used_asset_ids": ("真用了哪些资产", "资产 id 的列表，且必须是 active 的资产"),
    "asset": ("资产全文", "history 里存的是资产当时那份全文"),
    "details": (
        "形态专属细节",
        "按 kind 填：module 要 reuse_points + interface；"
        "pitfall 要 triggers + prechecks + recovery；workflow 要 steps + acceptance",
    ),
    "reuse_points": ("可复用的点", "一条一句，例：列定义工厂"),
    "interface": ("接口长什么样", "例：createColumns(orderState)"),
    "triggers": ("什么时候会踩", "一条一句，例：货架层数×每层数直接相乘"),
    "prechecks": ("动手前先核什么", "一条一句，例：先核每层实放数"),
    "recovery": ("踩了怎么回来", "例：按层回数，差一位就重盘那一层"),
    "steps": ("步骤", "按顺序一条一句"),
    "acceptance": ("怎么算做完", "一条一句，能验证的"),
    "kind": ("资产形态", "module / pitfall / workflow 三种之一"),
    "status": ("状态", "candidate 刚存下的候选 / active 能被挑出来 / retired 退役"),
    "scope": ("适用范围", "global 哪个项目都能用 / project 只给一个项目用"),
}
FIELD_HELP_FALLBACK = "这一栏该填什么还没写进说明；先用 intent asset-save --example 拿一份填满的样子，照着这一栏改。"


def field_help(name: object) -> tuple[str, str]:
    """栏名 → （人话栏名，这一栏填什么）；认不出来就带着原名，别静默成一句空话。"""
    key = str(name)
    for candidate in (key, key.split(".")[-1]):
        if candidate in FIELD_HELP:
            return FIELD_HELP[candidate]
    return ("「" + key + "」", FIELD_HELP_FALLBACK)


# 写坏的那一栏现在是什么类型，说成中文。第 99 轮改：以前这里直接 `type(value).__name__`，
# 于是 `asset-use --input {}` 一句报错里连印七次「（NoneType）」——栏名、怎么补都在，
# 唯独「这一栏根本没出现」被印成了 Python 的类型名。`None` 在这一面只有一个意思：
# JSON 里没这一栏（或写成 null），所以按 intent.py 既有的说法叫「（没给）」。
SHOWN_TYPE_WORDS = {
    type(None): "（没给）",
    list: "（列表）",
    dict: "（对象）",
}


def shown(value: object) -> str:
    """把写错的值原样带出来：空串「（空）」、没这一栏「（没给）」、类型不对给中文类型。"""
    if isinstance(value, str):
        return value if value.strip() else "（空）"
    if isinstance(value, bool):
        return "（true）" if value else "（false）"
    if isinstance(value, (int, float)):
        return str(value)
    word = SHOWN_TYPE_WORDS.get(type(value))
    if word:
        return word
    return "（认不出的类型：" + type(value).__name__ + "）"


def _text(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        label, what = field_help(name)
        raise ValueError(f"缺「{label}」这一栏：不能是空的。{what}")


def _identifier(value: object, name: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{0,95}", value
    ):
        label, what = field_help(name)
        raise ValueError(
            f"「{label}」不是合法 id：「{shown(value)}」。"
            "只收小写字母、数字和连字符，最长 96 位，不能以连字符开头或结尾。"
            f"{what}"
        )


def _texts(value: object, name: str, *, allow_empty: bool = False) -> None:
    """空列表和「给错了类型」是两件不同的事：前者是没想好，后者是格式不对。"""
    label, what = field_help(name)
    if not isinstance(value, list):
        allowed = "，没有就先空着写 []" if allow_empty else "，至少一条"
        raise ValueError(
            f"「{label}」要给一列表（[] 里放文字{allowed}），"
            f"现在给的是 {shown(value)}。{what}"
        )
    if not value and not allow_empty:
        raise ValueError(
            f"「{label}」是空列表：这一栏必填，至少要写一条。{what}\n"
            "  空列表和「类型写错了」是两件事：前者是还没想清边界，后者是格式不对，"
            "别只把格式改对就当填了。"
        )
    for item in value:
        _text(item, name)
    repeated = sorted({item for item in value if value.count(item) > 1})
    if repeated:
        raise ValueError(
            f"「{label}」里有重复条目：{'、'.join(repeated)}。同一件事只写一次。"
        )


def _collect(errors: list[str], check) -> None:
    """跑一项检查，出错就记下来：契约有九个字段，不该改一处报一处。"""
    try:
        check()
    except ValueError as exc:
        errors.append(str(exc))


def _add(errors: list[str], message: str) -> None:
    if message not in errors:
        errors.append(message)


def _report(errors: list[str]) -> None:
    if not errors:
        return
    raise ValueError("\n".join(errors))


def _source(value: object) -> None:
    if not isinstance(value, dict):
        raise ValueError(
            "「原话出处」要给一个对象，两栏都填："
            '{"reference": "这句话从哪来（例：2026-12-29 盘货复盘）", '
            '"quote": "本人当时说的那句原话"}'
        )
    for field in ("reference", "quote"):
        _text(value.get(field), f"source.{field}")


def _scope(value: dict, projects: dict | None) -> None:
    scope = value.get("scope")
    if scope not in {"global", "project"}:
        raise ValueError(
            "「适用范围」(scope) 只有两种：global（哪个项目都能用）或 "
            f"project（只给一个项目用），现在给的是「{shown(scope)}」。"
        )
    if scope == "global":
        if value.get("project_id") is not None:
            raise ValueError(
                "scope 写了 global，就不能再带 project_id："
                "要么去掉这一栏，要么把 scope 改成 project 并填上项目 id。"
            )
        return
    _identifier(value.get("project_id"), "project_id")
    if projects is not None and value["project_id"] not in projects:
        registered = sorted(projects)
        if registered:
            shown_list = "、".join(registered[:8])
            more = "（共 %d 个，用 intent project 看全）" % len(registered) if len(registered) > 8 else ""
            hint = f"现在已登记的是：{shown_list}{more}；换一个，或先用 intent project 登记新的。"
        else:
            hint = "库里还没有登记任何项目，先跑 intent project 建一个。"
        raise ValueError(
            f"这个项目 id 在库里找不到：「{shown(value.get('project_id'))}」。"
            "scope 是 project 时，project_id 必须是已经登记过的项目 id（登记用 intent project）。"
            + hint
        )


def validate_asset(asset: dict, projects: dict | None = None) -> None:
    """校验资产契约；active 表示可检索的工程资产，不表示用户偏好。

    一次把该说的都说清：`asset-save` 的契约有九个必填字段，改一处报一处，
    人就得来回交八趟才知道自己到底要写什么；缺的字段名一次给全，改一遍就够。
    """
    if not isinstance(asset, dict):
        raise ValueError(
            "一份资产要是对象（用 intent asset-save --example 拿一份填满的样子）。"
        )
    if asset.get("kind") not in KINDS:
        raise ValueError(
            "「资产形态」(kind) 只有 "
            + " / ".join(sorted(KINDS))
            + f" 三种，现在给的是「{shown(asset.get('kind'))}」。"
        )
    errors: list[str] = []
    _collect(errors, lambda: _identifier(asset.get("id"), "asset.id"))
    _collect(errors, lambda: _scope(asset, projects))
    if asset.get("status") not in STATUSES:
        _add(
            errors,
            "「状态」(status) 只有 "
            + " / ".join(sorted(STATUSES))
            + f" 三种，现在给的是「{shown(asset.get('status'))}」。"
            "candidate 是刚存下的候选，active 才是能被 assets / brief 挑出来的。",
        )
    for field in ("statement", "authoritative_ref"):
        _collect(errors, lambda field=field: _text(asset.get(field), field))
    for field in ("conditions", "exclusions", "keywords"):
        _collect(errors, lambda field=field: _texts(asset.get(field), field))
    _collect(errors, lambda: _source(asset.get("source")))
    evidence = asset.get("evidence")
    _collect(errors, lambda: _texts(evidence, "evidence", allow_empty=True))
    if asset.get("status") == "active" and isinstance(evidence, list) and not evidence:
        _add(
            errors,
            "status 写了 active 就必须有证据：至少一条能回看的东西"
            "（跑过的测试、复盘日期、线上记录）。candidate 阶段可以先空着。",
        )
    details = asset.get("details")
    if not isinstance(details, dict):
        _add(
            errors,
            "「details」要给一个对象，按 kind 填：module 要 reuse_points + interface；"
            "pitfall 要 triggers + prechecks + recovery；"
            "workflow 要 steps + acceptance。",
        )
    else:
        for field, field_type in DETAILS[asset["kind"]].items():
            if field_type is list:
                _collect(
                    errors,
                    lambda field=field: _texts(details.get(field), f"details.{field}"),
                )
            else:
                _collect(
                    errors,
                    lambda field=field: _text(details.get(field), f"details.{field}"),
                )
    _report(errors)


def empty_catalog() -> dict:
    return {"schema_version": 1, "revision": 0, "assets": [], "history": [], "uses": []}


def _asset_map(catalog: dict) -> dict:
    return {asset["id"]: asset for asset in catalog["assets"]}


def validate_use(usage: dict, catalog: dict, projects: dict | None = None) -> None:
    """历史使用可指向现已退役资产；新使用的有效状态在规划时检查。"""
    if not isinstance(usage, dict):
        raise ValueError(
            "一条使用记录要是对象（intent asset-use --example 打出来的那份，照着换内容）。"
        )
    errors: list[str] = []
    _collect(errors, lambda: _identifier(usage.get("id"), "use.id"))
    _collect(errors, lambda: _scope(usage, projects))
    _collect(errors, lambda: _source(usage.get("source")))
    result = usage.get("result")
    if result not in {"unknown", "verified", "corrected"}:
        _add(
            errors,
            "「这次用得怎么样」(result) 只有三种：verified（照它做对了）/ "
            "corrected（被纠正了）/ unknown（还没确认），"
            f"现在给的是「{shown(result)}」。",
        )
    evidence = usage.get("evidence")
    _collect(errors, lambda: _texts(evidence, "evidence", allow_empty=True))
    if result in {"verified", "corrected"} and not (
        isinstance(evidence, list) and evidence
    ):
        _add(
            errors,
            "result 写了 verified 或 corrected 就得给证据：至少一条能回看的东西"
            "（跑过的测试、复盘日期）。只有 unknown 才能空着。",
        )
    assets = _asset_map(catalog)
    for field in ("retrieved_asset_ids", "used_asset_ids"):
        ids = usage.get(field)
        _collect(errors, lambda field=field, ids=ids: _texts(ids, field, allow_empty=True))
        if not isinstance(ids, list):
            continue
        for asset_id in ids:
            label, _ = field_help(field)
            if asset_id not in assets:
                _add(
                    errors,
                    f"「{label}」里的 id 在库里找不到：「{shown(asset_id)}」。"
                    "先 intent assets 看现有资产 id。",
                )
                continue
            asset = assets[asset_id]
            if asset["scope"] == "project" and (
                usage.get("scope") != "project"
                or asset["project_id"] != usage.get("project_id")
            ):
                _add(
                    errors,
                    f"「{label}」里的「{shown(asset_id)}」属于别的项目："
                    "要么换成当前项目的资产，"
                    "要么把这条使用记录登记在它自己的项目下。",
                )
    _report(errors)


def validate_catalog(catalog: dict, projects: dict | None = None) -> None:
    if not isinstance(catalog, dict) or catalog.get("schema_version") != 1:
        current = (
            catalog.get("schema_version") if isinstance(catalog, dict) else catalog
        )
        raise ValueError(
            "资产库的 schema_version 不是 1（现在是「"
            + shown(current)
            + "」）：这份文件是别的版本写的，别覆盖——"
            "先备份 data/capabilities.json 再升级。"
        )
    if type(catalog.get("revision")) is not int or catalog["revision"] < 0:
        raise ValueError(
            "「revision」要是非负整数，现在是「"
            + shown(catalog.get("revision"))
            + "」：这一栏由工具自己加，别手改。"
        )
    for field in ("assets", "history", "uses"):
        if not isinstance(catalog.get(field), list):
            raise ValueError(
                "资产库里「"
                + field
                + "」要给列表（assets / history / uses 三个都是），现在是「"
                + shown(catalog.get(field))
                + "」。"
            )
    for asset in catalog["assets"]:
        validate_asset(asset, projects)
    ids = [asset["id"] for asset in catalog["assets"]]
    repeated = sorted({item for item in ids if ids.count(item) > 1})
    if repeated:
        raise ValueError(
            "资产 id 重复了：「"
            + "、".join(repeated)
            + "」在 assets 里出现了不止一次。同一个 id 只能有一份；"
            "改旧的就走 upsert，别新增一份。"
        )
    for entry in catalog["history"]:
        if not isinstance(entry, dict):
            raise ValueError(
                "history 里每一条都要是对象，形如 "
                '{"asset": {…}, "recorded_at": "2026-12-29T00:00:00+00:00"}。'
            )
        validate_asset(entry.get("asset"), projects)
        _text(entry.get("recorded_at"), "history.recorded_at")
        if entry["asset"]["id"] not in ids:
            raise ValueError(
                "history 里有一条指向的资产 id「"
                + shown(entry["asset"]["id"])
                + "」在 assets 里已经没有了：历史不能指向不存在的资产。"
            )
    use_ids = []
    for usage in catalog["uses"]:
        validate_use(usage, catalog, projects)
        use_ids.append(usage["id"])
    repeated_uses = sorted({item for item in use_ids if use_ids.count(item) > 1})
    if repeated_uses:
        raise ValueError(
            "使用记录 id 重复了：「"
            + "、".join(repeated_uses)
            + "」在 uses 里出现了不止一次。"
        )


def load_catalog(root: Path, projects: dict | None = None) -> dict:
    """未安装资产库兼容为空；已存在的损坏文件必须报错，禁止重置。"""
    path = root / "data/capabilities.json"
    if not path.exists():
        return empty_catalog()
    try:
        catalog = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        # 这个文件里是手写的资产，坏了不能悄悄重建：说清是哪个文件、第几行。
        raise ValueError(
            f"资产库文件读不懂：{path} 第 {error.lineno} 行第 {error.colno} 列附近——"
            "尾逗号、单引号、注释这些 JSON 都不认。先备份这份文件再改，"
            "它不会自动重建，里面的资产删了就没了。"
        ) from error
    except UnicodeDecodeError as error:
        raise ValueError(
            f"资产库文件不是 UTF-8：{path}。另存成 UTF-8 再跑。"
        ) from error
    validate_catalog(catalog, projects)
    return catalog


def _check_revision(catalog: dict, expected_revision: int) -> None:
    """对不上就把两个数摆出来，并说清这是资产库自己的计数器。

    跟规则库撞 revision 的处理一样：说哪一步该做什么，别只回一句 reload。
    """
    actual = catalog["revision"]
    if type(expected_revision) is not int or expected_revision != actual:
        raise ValueError(
            f"资产库已经改过：现在是 rev {actual}，这次带的是 {expected_revision}。"
            "\n  它是资产库自己的计数器，不是规则库的 revision。"
            "\n  下一步：跑 intent assets，读输出里的 revision，再存一次；"
            "或省掉 --expected-revision，它自己取当前值。"
        )


def upsert_plan(
    catalog: dict,
    asset: dict,
    projects: dict,
    expected_revision: int,
    recorded_at: str,
) -> dict:
    """纯规划：同 ID 的修改保存旧版本，范围扩大必须另建资产并核验证据。"""
    validate_catalog(catalog, projects)
    _check_revision(catalog, expected_revision)
    validate_asset(asset, projects)
    _text(recorded_at, "recorded_at")
    result = deepcopy(catalog)
    existing = _asset_map(catalog).get(asset["id"])
    replacement = deepcopy(asset)
    replacement.pop("recorded_at", None)
    if existing is not None:
        identity = ("kind", "scope", "project_id")
        if any(existing.get(field) != asset.get(field) for field in identity):
            raise ValueError(
                "同一个 id 的 kind / scope / project_id 不能改："
                "要换形态、换范围、换项目就另建一份资产（换个 id），旧的那份留着——"
                "否则它的历史与使用记录会对不上。"
            )
        previous = {
            key: value for key, value in existing.items() if key != "recorded_at"
        }
        if previous == replacement:
            return result
        result["history"].append(
            {"asset": deepcopy(existing), "recorded_at": recorded_at}
        )
        index = next(
            index
            for index, item in enumerate(result["assets"])
            if item["id"] == asset["id"]
        )
        result["assets"][index] = {**replacement, "recorded_at": recorded_at}
    else:
        result["assets"].append({**replacement, "recorded_at": recorded_at})
    result["revision"] += 1
    validate_catalog(result, projects)
    return result


def _terms(value: str) -> set[str]:
    words = set(re.findall(r"[a-z0-9_-]+", value.lower()))
    for segment in re.findall(r"[\u3400-\u9fff]+", value):
        if len(segment) == 1:
            words.add(segment)
        words.update(segment[index : index + 2] for index in range(len(segment) - 1))
    return words


def select_assets(
    catalog: dict,
    query: str,
    project_id: str | None = None,
    limit: int = 3,
    budget: int = 3000,
    include_candidates: bool = False,
) -> dict:
    """透明词匹配；完整卡片不截断，超预算延后并告知调用方。"""
    validate_catalog(catalog)
    if type(limit) is not int or limit < 1 or type(budget) is not int or budget < 1:
        raise ValueError(
            "limit 与 budget 都要是正整数（现在 limit="
            + shown(limit)
            + "、budget="
            + shown(budget)
            + "）：前者是挑几份出来，后者是给多少字。"
        )
    query_terms = _terms(query)
    matches = []
    statuses = {"active", "candidate"} if include_candidates else {"active"}
    for asset in catalog["assets"]:
        if asset["status"] not in statuses:
            continue
        if asset["scope"] == "project" and asset["project_id"] != project_id:
            continue
        searchable = " ".join(
            [asset["statement"], *asset["keywords"], *asset["conditions"]]
        )
        score = len(query_terms & _terms(searchable))
        if query_terms and score == 0:
            continue
        matches.append((score, asset))
    matches.sort(key=lambda match: (-match[0], match[1]["id"]))
    cards = []
    chars = 0
    for score, asset in matches:
        # 原话只在展开时读取；条件、例外和类型专属检查始终随卡片携带。
        card = {
            key: deepcopy(value)
            for key, value in asset.items()
            if key not in {"source", "recorded_at"}
        }
        card["source_reference"] = asset["source"]["reference"]
        cost = len(json.dumps(card, ensure_ascii=False))
        if len(cards) < limit and chars + cost <= budget:
            cards.append(card)
            chars += cost
    deferred = len(matches) - len(cards)
    return {
        "revision": catalog["revision"],
        "assets": cards,
        "matched_count": len(matches),
        "deferred_count": deferred,
        "needs_expansion": deferred > 0,
        "context_chars": chars,
        "budget_chars": budget,
        "includes_candidates": include_candidates,
    }


def record_use_plan(
    catalog: dict,
    usage: dict,
    projects: dict,
    expected_revision: int,
    recorded_at: str,
) -> dict:
    """纯规划：使用记录追加且可重试；重复 ID 的内容差异不可覆盖历史。"""
    validate_catalog(catalog, projects)
    _check_revision(catalog, expected_revision)
    validate_use(usage, catalog, projects)
    _text(recorded_at, "recorded_at")
    result = deepcopy(catalog)
    payload = {
        key: deepcopy(value) for key, value in usage.items() if key != "recorded_at"
    }
    existing = next(
        (item for item in catalog["uses"] if item["id"] == usage["id"]), None
    )
    if existing:
        prior = {key: value for key, value in existing.items() if key != "recorded_at"}
        if prior != payload:
            raise ValueError(
                "这个使用记录 id 以前记过、内容却不一样：「"
                + shown(usage["id"])
                + "」。历史不能覆盖：要记新的就换个 id。"
            )
        return result
    assets = _asset_map(catalog)
    for asset_id in usage["used_asset_ids"]:
        if assets[asset_id]["status"] != "active":
            raise ValueError(
                "只有 active 的资产能记成「用上了」：「"
                + shown(asset_id)
                + "」现在是「"
                + shown(assets[asset_id]["status"])
                + "」。候选先改成 active 并补上证据，再记这次使用。"
            )
    result["uses"].append({**payload, "recorded_at": recorded_at})
    result["revision"] += 1
    validate_catalog(result, projects)
    return result
