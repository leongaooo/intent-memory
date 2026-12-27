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


def _text(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing non-empty text: {name}")


def _identifier(value: object, name: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{0,95}", value
    ):
        raise ValueError(f"Invalid {name}")


def _texts(value: object, name: str, *, allow_empty: bool = False) -> None:
    if not isinstance(value, list) or (not value and not allow_empty):
        raise ValueError(f"{name} must be a list of text")
    for item in value:
        _text(item, name)
    if len(value) != len(set(value)):
        raise ValueError(f"Duplicate {name}")


def _source(value: object) -> None:
    if not isinstance(value, dict):
        raise ValueError("source must be an object")
    for field in ("reference", "quote"):
        _text(value.get(field), f"source.{field}")


def _scope(value: dict, projects: dict | None) -> None:
    if value.get("scope") not in {"global", "project"}:
        raise ValueError("scope must be global or project")
    if value["scope"] == "global":
        if value.get("project_id") is not None:
            raise ValueError("Global asset/use cannot carry project_id")
        return
    _identifier(value.get("project_id"), "project_id")
    if projects is not None and value["project_id"] not in projects:
        raise ValueError("Unknown capability project")


def validate_asset(asset: dict, projects: dict | None = None) -> None:
    """校验资产契约；active 表示可检索的工程资产，不表示用户偏好。"""
    if not isinstance(asset, dict) or asset.get("kind") not in KINDS:
        raise ValueError("Unknown capability kind")
    _identifier(asset.get("id"), "asset.id")
    _scope(asset, projects)
    if asset.get("status") not in STATUSES:
        raise ValueError("Invalid capability status")
    for field in ("statement", "authoritative_ref"):
        _text(asset.get(field), field)
    for field in ("conditions", "exclusions", "keywords"):
        _texts(asset.get(field), field)
    _source(asset.get("source"))
    _texts(asset.get("evidence"), "evidence", allow_empty=True)
    if asset["status"] == "active" and not asset["evidence"]:
        raise ValueError("Active capability requires evidence")
    details = asset.get("details")
    if not isinstance(details, dict):
        raise ValueError("details must be an object")
    for field, field_type in DETAILS[asset["kind"]].items():
        if field_type is list:
            _texts(details.get(field), f"details.{field}")
        else:
            _text(details.get(field), f"details.{field}")


def empty_catalog() -> dict:
    return {"schema_version": 1, "revision": 0, "assets": [], "history": [], "uses": []}


def _asset_map(catalog: dict) -> dict:
    return {asset["id"]: asset for asset in catalog["assets"]}


def validate_use(usage: dict, catalog: dict, projects: dict | None = None) -> None:
    """历史使用可指向现已退役资产；新使用的有效状态在规划时检查。"""
    if not isinstance(usage, dict):
        raise ValueError("Capability use must be an object")
    _identifier(usage.get("id"), "use.id")
    _scope(usage, projects)
    _source(usage.get("source"))
    if usage.get("result") not in {"unknown", "verified", "corrected"}:
        raise ValueError("Invalid capability result")
    _texts(usage.get("evidence"), "evidence", allow_empty=True)
    if usage["result"] != "unknown" and not usage["evidence"]:
        raise ValueError("Verified/corrected use requires evidence")
    assets = _asset_map(catalog)
    for field in ("retrieved_asset_ids", "used_asset_ids"):
        _texts(usage.get(field), field, allow_empty=True)
        missing = [item for item in usage[field] if item not in assets]
        if missing:
            raise ValueError(_unknown_assets_message(missing))
        for asset_id in usage[field]:
            asset = assets[asset_id]
            if asset["scope"] == "project" and (
                usage["scope"] != "project"
                or asset["project_id"] != usage.get("project_id")
            ):
                owner = asset.get("project_id") or "全局"
                raise ValueError(
                    f"资产 {asset_id} 属于项目「{owner}」，这次使用记在"
                    f"{'全局' if usage['scope'] == 'global' else '项目「' + str(usage.get('project_id')) + '」'}，"
                    "两边的范围对不上：把使用记到它所属的项目，或者换成这个项目自己的资产"
                )


def validate_catalog(catalog: dict, projects: dict | None = None) -> None:
    if not isinstance(catalog, dict) or catalog.get("schema_version") != 1:
        raise ValueError("Unsupported capability schema; preserve data")
    if type(catalog.get("revision")) is not int or catalog["revision"] < 0:
        raise ValueError("Invalid capability revision")
    for field in ("assets", "history", "uses"):
        if not isinstance(catalog.get(field), list):
            raise ValueError(f"Capability {field} must be a list")
    for asset in catalog["assets"]:
        validate_asset(asset, projects)
    ids = [asset["id"] for asset in catalog["assets"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate capability ID")
    for entry in catalog["history"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid capability history")
        validate_asset(entry.get("asset"), projects)
        _text(entry.get("recorded_at"), "history.recorded_at")
        if entry["asset"]["id"] not in ids:
            raise ValueError("Orphan capability history")
    use_ids = []
    for usage in catalog["uses"]:
        validate_use(usage, catalog, projects)
        use_ids.append(usage["id"])
    if len(use_ids) != len(set(use_ids)):
        raise ValueError("Duplicate capability use ID")


def load_catalog(root: Path, projects: dict | None = None) -> dict:
    """未安装资产库兼容为空；已存在的损坏文件必须报错，禁止重置。"""
    path = root / "data/capabilities.json"
    catalog = (
        json.loads(path.read_text(encoding="utf-8-sig"))
        if path.exists()
        else empty_catalog()
    )
    validate_catalog(catalog, projects)
    return catalog


def _unknown_assets_message(ids: list[str]) -> str:
    """资产 id 不存在时的中文说法；和 asset-show 那句保持同一个口径。"""
    listed = "、".join(ids)
    return (
        f"没有这些资产：{listed}。先 intent assets --query \"<关键词>\" 看有哪些，"
        "不带词就看全部（候选资产要加 --include-candidates）"
    )


def _check_revision(catalog: dict, expected_revision: int) -> None:
    if type(expected_revision) is not int or expected_revision != catalog["revision"]:
        raise ValueError(
            f"资产的 revision 变了：按 {expected_revision!r} 存，库里现在是 "
            f"{catalog['revision']}。先 intent assets 看一眼，"
            f"再用 --expected-revision {catalog['revision']} 重存"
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
                "改资产的 kind 或范围（全局/项目）不能原地改：旧 id 留着不动，"
                "换一个新的 id 再存一份"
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
        raise ValueError("Capability limit and budget must be positive integers")
    query_terms = _terms(query)
    matches = []
    hidden = 0
    statuses = {"active", "candidate"} if include_candidates else {"active"}
    for asset in catalog["assets"]:
        if asset["status"] not in statuses:
            # 候选资产被默认藏起来是有意的（没有证据不能直接用），
            # 但得让用户知道「刚存的那条在这儿」，否则 `assets` 回空像存丢了。
            if asset["status"] == "candidate":
                hidden += 1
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
        # 资产的 revision 与判断库的 revision 是两本账，名字要分开，
        # 否则用户会拿 intent check 的 revision 去存资产，被拒还不知道该填几。
        "asset_revision": catalog["revision"],
        "assets": cards,
        "matched_count": len(matches),
        "hidden_candidates": hidden,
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
    # 先认资产、再看 revision：资产压根没存在过时，说「revision 变了、按 0 重存」
    # 是把人往死路上带——按 0 重存还是找不到它。
    assets = _asset_map(catalog)
    if isinstance(usage, dict):
        for field in ("retrieved_asset_ids", "used_asset_ids"):
            missing = [
                item
                for item in usage.get(field) or []
                if isinstance(item, str) and item not in assets
            ]
            if missing:
                raise ValueError(_unknown_assets_message(missing))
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
                f"这次用的 id {usage['id']} 库里已经有了，内容还不一样："
                "要么换成新的 id，要么把这次的内容改回原来那条"
            )
        return result
    assets = _asset_map(catalog)
    for asset_id in usage["used_asset_ids"]:
        if assets[asset_id]["status"] != "active":
            raise ValueError(
                f"资产 {asset_id} 现在是 {assets[asset_id]['status']}，还不能记成「用上了」："
                "先给它补证据（asset-save），状态变成 active 再记"
            )
    result["uses"].append({**payload, "recorded_at": recorded_at})
    result["revision"] += 1
    validate_catalog(result, projects)
    return result
