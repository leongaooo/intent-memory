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

KIND_WORDS = {
    "module": "module（一段能直接拿走的代码/模块件）",
    "pitfall": "pitfall（踩过的坑，连同怎么绕开）",
    "workflow": "workflow（一条能照着做的流程）",
}
STATUS_WORDS = {
    "candidate": "candidate（先存着，还不能被检索用上）",
    "active": "active（能被检索用上，必须有 evidence）",
    "retired": "retired（退役，只留着存档）",
}
RESULT_WORDS = {
    "unknown": "unknown（还不知道有没有用）",
    "verified": "verified（证实有用）",
    "corrected": "corrected（有用，但得改一改）",
}
SCOPE_WORDS = {
    "global": "global（全局通用，哪个项目都能用）",
    "project": "project（只在这个项目里用）",
}
FIELD_WORDS = {
    "id": "这份资产的 id",
    "asset.id": "这份资产的 id",
    "use.id": "这次使用的 id",
    "project_id": "项目 id（要跟 `intent project --id` 登记的那个一致）",
    "statement": "一句话结论：它到底解决什么问题",
    "authoritative_ref": "权威出处：哪份文档、哪条命令能证实它",
    "source": "出处：这份东西从哪里来",
    "source.reference": "出处指向：文件、链接，或哪次会话",
    "source.quote": "原话：出处里那句话",
    "evidence": "证据：跑过的输出、日志路径或截图路径",
    "conditions": "什么时候适用",
    "exclusions": "什么时候别用",
    "keywords": "检索关键词",
    "details": "细节：按 kind 填不同的字段",
    "details.reuse_points": "能直接拿走复用的地方",
    "details.interface": "接口/入口：怎么调用它",
    "details.triggers": "什么现象会撞上这个坑",
    "details.prechecks": "用之前先查什么",
    "details.recovery": "出问题后怎么救回来",
    "details.steps": "照着做的步骤",
    "details.acceptance": "怎么算做完",
    "history.recorded_at": "这条历史的记录时间",
}
ID_RULE = "小写字母或数字开头，后面只能是小写字母、数字和连字符（例 a-reuse-notes）"


def _label(name: str) -> str:
    word = FIELD_WORDS.get(name)
    return f"{name}（{word}）" if word else name


def text_message(name: str, value: object) -> str:
    """分「缺这个键」「不是文字」「是空的」三件事，别用一句话糊过去。"""
    label = _label(name)
    if value is None:
        return f"缺 {label}：这个键要写成一句话"
    if not isinstance(value, str):
        return f"{label} 要是文字，现在给的是 {type(value).__name__}：改成一个字符串"
    return f"{label} 是空的：至少写一个字"


def text_news(value: object) -> str:
    if isinstance(value, str) and value.strip():
        return f"「{value.strip()}」"
    return "现在给的不是非空文字"


def list_message(name: str, value: object, allow_empty: bool) -> str:
    label = _label(name)
    tail = (
        "没有内容就写空数组 []，但这个键要在"
        if allow_empty
        else "这里至少要写一条"
    )
    if value is None:
        return f"缺 {label}：{tail}"
    return (
        f"{label} 要是一个数组，现在给的是 {type(value).__name__}；"
        f"每项是一条文字，{tail}"
    )


def _text(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(text_message(name, value))


def identifier_message(name: str, value: object) -> str:
    label = _label(name)
    if value is None:
        return f"缺 {label}：{ID_RULE}"
    return f"{label} 写成 {text_news(value)} 不行：{ID_RULE}"


def _identifier(value: object, name: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{0,95}", value
    ):
        raise ValueError(identifier_message(name, value))


def _texts(value: object, name: str, *, allow_empty: bool = False) -> None:
    label = _label(name)
    if not isinstance(value, list):
        raise ValueError(list_message(name, value, allow_empty))
    if not value and not allow_empty:
        raise ValueError(f"{label} 是空数组：这里至少要写一条")
    for index, item in enumerate(value, 1):
        if not isinstance(item, str):
            raise ValueError(f"{label} 第 {index} 项不是文字：每项都要是一条文字")
        if not item.strip():
            raise ValueError(f"{label} 第 {index} 项是空的：每项都要是一条非空文字")
    if len(value) != len(set(value)):
        repeated = next(item for item in value if value.count(item) > 1)
        raise ValueError(f"{label} 里有重复项 {text_news(repeated)}：一条只写一次")


def _source(value: object) -> None:
    if not isinstance(value, dict):
        if value is None:
            raise ValueError(
                "缺 source：出处要是个对象，写两样东西——"
                "source.reference（文件、链接或哪次会话）与 source.quote（里面那句话）"
            )
        raise ValueError(
            f"source 要是个对象（{{\"reference\": …, \"quote\": …}}），"
            f"现在给的是 {type(value).__name__}"
        )
    for field in ("reference", "quote"):
        _text(value.get(field), f"source.{field}")


def _scope_options() -> str:
    return " / ".join(SCOPE_WORDS[key] for key in ("global", "project"))


def _scope(value: dict, projects: dict | None) -> None:
    scope = value.get("scope")
    if scope not in SCOPE_WORDS:
        if scope is None:
            raise ValueError(f"缺 scope：只有两个范围，{_scope_options()}")
        raise ValueError(f"scope 写成 {text_news(scope)}：只有两个范围，{_scope_options()}")
    if scope == "global":
        if value.get("project_id") is not None:
            raise ValueError(
                "scope 是 global 却带了 project_id：全局的不属于任何项目，"
                "把 project_id 删掉；只想在这个项目里用，就改成 scope: project"
            )
        return
    _identifier(value.get("project_id"), "project_id")
    if projects is not None and value["project_id"] not in projects:
        known = "、".join(sorted(projects)) if projects else "（还没有登记任何项目）"
        raise ValueError(
            f"project_id {text_news(value['project_id'])} 还没登记："
            f"先 `intent project --id {value['project_id']} --name … --workspace …` 登记，"
            f"或者改成已登记的：{known}"
        )


def kind_message(value: object) -> str:
    listed = " / ".join(KIND_WORDS[key] for key in ("module", "pitfall", "workflow"))
    if value is None:
        return f"缺 kind：这份资产属于哪一种？只有三种，{listed}"
    return f"kind 写成 {text_news(value)}：只有三种，{listed}"


def status_message(value: object) -> str:
    listed = " / ".join(STATUS_WORDS[key] for key in ("candidate", "active", "retired"))
    if value is None:
        return f"缺 status：只有三种，{listed}"
    return f"status 写成 {text_news(value)}：只有三种，{listed}"


def result_message(value: object) -> str:
    listed = " / ".join(
        RESULT_WORDS[key] for key in ("unknown", "verified", "corrected")
    )
    if value is None:
        return f"缺 result：这次用下来怎么样？只有三种，{listed}"
    return f"result 写成 {text_news(value)}：只有三种，{listed}"


def details_message(kind: object, value: object) -> str:
    wanted = DETAILS.get(kind, {})
    fields = "、".join(
        f"{field}（{'数组' if field_type is list else '文字'}）"
        for field, field_type in wanted.items()
    ) or "（未知 kind，没有可填的字段）"
    if value is None:
        return f"缺 details：{kind} 的 details 是个对象，要写 {fields}"
    return (
        f"details 要是个对象（{{…}}），现在给的是 {type(value).__name__}；"
        f"{kind} 的 details 要写 {fields}"
    )


def validate_asset(asset: dict, projects: dict | None = None) -> None:
    """校验资产契约；active 表示可检索的工程资产，不表示用户偏好。"""
    if not isinstance(asset, dict):
        raise ValueError(
            f"asset-save 的输入要是一个 JSON 对象（{{…}}），现在读到的是 {type(asset).__name__}"
        )
    if asset.get("kind") not in KINDS:
        raise ValueError(kind_message(asset.get("kind")))
    _identifier(asset.get("id"), "asset.id")
    _scope(asset, projects)
    if asset.get("status") not in STATUSES:
        raise ValueError(status_message(asset.get("status")))
    for field in ("statement", "authoritative_ref"):
        _text(asset.get(field), field)
    for field in ("conditions", "exclusions", "keywords"):
        _texts(asset.get(field), field)
    _source(asset.get("source"))
    _texts(asset.get("evidence"), "evidence", allow_empty=True)
    if asset["status"] == "active" and not asset["evidence"]:
        raise ValueError(
            "status 是 active（要被检索用上）就得有 evidence："
            "把跑过的输出、日志路径写进 evidence 数组；还没证据就先存成 status: candidate"
        )
    details = asset.get("details")
    if not isinstance(details, dict):
        raise ValueError(details_message(asset["kind"], details))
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
        raise ValueError(
            f"asset-use 的输入要是一个 JSON 对象（{{…}}），现在读到的是 {type(usage).__name__}"
        )
    _identifier(usage.get("id"), "use.id")
    _scope(usage, projects)
    _source(usage.get("source"))
    if usage.get("result") not in RESULT_WORDS:
        raise ValueError(result_message(usage.get("result")))
    _texts(usage.get("evidence"), "evidence", allow_empty=True)
    if usage["result"] != "unknown" and not usage["evidence"]:
        raise ValueError(
            f"result 是 {usage['result']} 就得有 evidence：把这次用它的证据写进 evidence 数组；"
            "还没证据就把 result 改成 unknown"
        )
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
        raise ValueError(
            "这份 capabilities.json 的 schema_version 不是 1：不是本版能读的格式，" 
            "先别动它（备份后手工看，别让程序覆盖）"
        )
    if type(catalog.get("revision")) is not int or catalog["revision"] < 0:
        raise ValueError(
            "capabilities.json 里的 revision 不对：要是不小于 0 的整数，"
            "这个数由程序自己维护，别手改"
        )
    for field in ("assets", "history", "uses"):
        if not isinstance(catalog.get(field), list):
            raise ValueError(
                f"capabilities.json 里的 {field} 要是一个数组，"
                f"现在读到的是 {type(catalog.get(field)).__name__}"
            )
    for asset in catalog["assets"]:
        validate_asset(asset, projects)
    ids = [asset["id"] for asset in catalog["assets"]]
    if len(ids) != len(set(ids)):
        raise ValueError(
            "capabilities.json 里有两份资产用了同一个 id："
            "把其中一份的 id 改掉，或者删掉重复的那份"
        )
    for entry in catalog["history"]:
        if not isinstance(entry, dict):
            raise ValueError(
            "capabilities.json 的 history 里有一条不是对象："
            "这份文件被手改坏了，先备份再看"
        )
        validate_asset(entry.get("asset"), projects)
        _text(entry.get("recorded_at"), "history.recorded_at")
        if entry["asset"]["id"] not in ids:
            raise ValueError(
            "capabilities.json 的 history 里有一条指向的资产已经不在 assets 里："
            "这份文件被手改坏了，先备份再看"
        )
    use_ids = []
    for usage in catalog["uses"]:
        validate_use(usage, catalog, projects)
        use_ids.append(usage["id"])
    if len(use_ids) != len(set(use_ids)):
        raise ValueError(
            "capabilities.json 里有两笔使用记录用了同一个 id："
            "这份文件被手改坏了，先备份再看"
        )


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
        raise ValueError(
            "limit 与 budget 要是正整数：limit 是这次最多给几条，budget 是字数上限"
        )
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
