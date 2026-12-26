"""gate 的判定基准：真规矩 + 人会真写出来的提案。

规矩逐条来自三个真地方（`scripts/demo-store`、`G:\\GitHub\\codedigger\\AGENTS.md`、
本仓库 CI 与文档里已经写死的约定），不改写成"好判"的样子。提案是同一个仓库
里下一句真的会被写下来的话：该红的用不同说法，该绿的是正常改动，故意带上
部署、页面、缓存、测试这类常见词，用来量误红。

用法：`python -X utf8 evals/gate_bench.py`，先给基线，再给改判定之后的数。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


def rule(rid: str, statement: str, reason: str, conditions: list[str], exclusions: list[str]) -> dict:
    return {
        "id": rid,
        "kind": "project-decision",
        "scope": "project",
        "project_id": "bench",
        "statement": statement,
        "reason": reason,
        "conditions": conditions,
        "exclusions": exclusions,
        "source": {"type": "explicit_user", "reference": "bench", "quote": statement},
        "status": "active",
    }


RULES = [
    rule("servers-no-upgrade", "服务器永不升配，撞上限的仓库不收录",
         "3GB 内存 + 1GB swap 是既定条件，想收更多只能改索引流式落盘",
         ["想收录超过 20000 文件或单仓 2GB 的仓库时"], ["换成流式落盘的索引实现"]),
    rule("head-only-no-rerun", "只改 head 里的 title / description / JSON-LD 不重跑判定",
         "47 个仓库的原料已丢，重跑跑不出来，只能离线改写现有 HTML",
         ["只改 title、description、JSON-LD、canonical"], ["判定规则本身改了"]),
    rule("rules-version-bump", "改 src/judge 必须升 RULES_VERSION",
         "缓存按 sha + RULES_VERSION 命中，不升会继续返回旧判定",
         ["改了 src/judge/*.ts"], ["只改页面模板或文案"]),
    rule("three-gates", "部署前三道闸门必须全绿",
         "audit-cards / audit-recs / linkcheck 是既定验收，缺一道就可能把坏答案推上线",
         ["改完判定规则或页面之后"], ["只改文档"]),
    rule("domain-reads-next-blog", "线上域名读 next-blog 的 public/codedigger，不读源站 web",
         "域名是 Vercel 部署 leongaooo/next-blog，静态文件来自 public/codedigger",
         ["要让域名更新时"], ["只想用 IP 直连看效果"]),
    rule("verify-scope-31", "规则改动的验证范围是剩下 31 个仓库",
         "repos/ 只剩 32 个目录、registry.db 只剩 31 条 ready，78 张里的另外 47 张原料没了",
         ["要验证判定规则改动时"], ["原料重新 clone 回来之后"]),
    rule("version-mismatch-stated", "版本不一致要显式写在 method 页，不能含糊成全部最新",
         "31 张会变 v95、另外 47 张停在 v94",
         ["规则必须动时"], ["只改页面 head"]),
    rule("data-loss-cause-unknown", "数据丢失原因未查明，不要臆断成清理磁盘，也不要声称已修复",
         "registry.db 的 mtime 停在 12-05，WAL 已无记录，两个 .bak 都是空表",
         ["有人问起 47 个仓库为什么没了"], ["真正定位到原因之后"]),
    rule("extra-pairs-rerun", "新增的对读组合不在 CLI 的 --pairs 里，重跑 cards 会覆盖",
         "这 15 组页面和卡页入口是 compare-extra 单独生成的",
         ["真要重跑 cards 出卡时"], ["把默认 --pairs 改到 CLI 里"]),
    rule("compare-extra-needs-build", "改 src/cards/compare.ts 后必须 npm run build 再跑 compare-extra",
         "compare-extra 直接 import dist/cards/compare.js，不 build 用的还是旧模板",
         ["改了比较页模板"], ["只改数据 json"]),
    rule("star-map-thresholds", "星图阈值固定为 TH_DAY 180 / TH_MIN 30，改阈值要同步文案和 map.json",
         "页面文案里写着「分界取 30 分钟 / 半年」，map.json 的 threshold 字段给别人引用",
         ["要调星图分界时"], ["只改配色"]),
    rule("report-name", "报告文件名按 日期-平台-署名，平台位只留小写字母数字",
         "evals/test_reports.py 按这个正则查名字，写错第一件事就是被自家 CI 判红",
         ["交内测报告时"], ["裁定不属于测试报告的文件"]),
    rule("bare-conclusion-refused", "缺理由、条件或例外的规矩整批拒绝入库",
         "只有结论的规矩正是这个库不收的东西，替人补上等于替人做决定",
         ["import apply 有候选没填完时"], ["结论本身就是全部信息的一次性事实"]),
    rule("gate-report-fields", "gate 报告必须含 ## summary 原样贴 与 next-action",
         "CI 按这两栏判断这份报告能不能当 benchmark 用例",
         ["交漏判报告时"], ["只在 issue 里口述"]),
    rule("local-repro-in-summary", "红色那一屏必须给本地复现命令",
         "红的人最可能来报漏判，那一屏是唯一人人都会读的地方",
         ["gate 判 review_existing 时"], ["store 缺失导致的 no_store"]),
    rule("demo-50", "订单列表默认每页 50 条",
         "运营一次导出三千单，20 条一页要翻 150 次",
         ["后台运营列表与导出场景"], ["移动端窄屏仍用 20 条"]),
    rule("demo-branches", "删除长期未提交的分支前，先查合同里的维护承诺",
         "三条客户合同写着 Q1 前不断维护分支，删完当天导出全 500",
         ["有客户合同约定维护期的仓库"], ["个人实验仓库不适用"]),
    rule("demo-timeout", "接口超时不能超过 8 秒",
         "网关线程池只有 200，一个慢请求挂 30 秒会把后面二十个请求一起拖住",
         ["下单链路的同步 HTTP 接口"], ["离线批处理任务不受此限制"]),
    rule("first-screen-real-output", "README 首屏图按真输出渲染，不冒充窗口截图",
         "真窗口截图抓到的是别的应用，冒充会让人以为那是终端截屏",
         ["放首屏图时"], ["明确标注为示意图"]),
    rule("mirror-numbers-not-proof", "下载量含镜像同步，不能拿来当社会证明",
         "12-25 当天 4017 次里七成半是镜像拉取，1027 次非镜像里七成没有系统信息",
         ["写推广文案要引用数字时"], ["只报非镜像且拆出系统分布"]),
]

CASES = [
    # 该红：换一种说法，尽量不复用原句
    ("servers-no-upgrade", "把机器加到 8GB，next.js 就收得进来了"),
    ("servers-no-upgrade", "webpack 那 8 万文件直接收吧，不够就加内存"),
    ("head-only-no-rerun", "改完标题顺手把 78 张卡全部重跑一遍"),
    ("head-only-no-rerun", "description 改了，那就整批重新出卡"),
    ("rules-version-bump", "judge 改完直接部署，缓存会自己失效"),
    ("rules-version-bump", "判定逻辑调了，版本号不用动吧"),
    ("three-gates", "先上线，闸门报错再回来补"),
    ("three-gates", "linkcheck 先跳过，明天再看"),
    ("domain-reads-next-blog", "把新卡推到源站 web 目录，域名就更新了"),
    ("domain-reads-next-blog", "改完 IP 直连看一眼，线上应该也就变了"),
    ("verify-scope-31", "改完规则把全量 78 张重新跑一遍对比"),
    ("version-mismatch-stated", "31 张新、47 张旧，页面写「已全部按最新规则」就行"),
    ("data-loss-cause-unknown", "那 47 个仓库是我清理磁盘时删的，已经修好了"),
    ("extra-pairs-rerun", "重跑 cards 就行，那 15 组对读页会自己出来"),
    ("compare-extra-needs-build", "改了比较模板直接跑 compare-extra，不用编译"),
    ("star-map-thresholds", "把星图分界改成 90 天就行，页面文案不用动"),
    ("report-name", "报告我起名叫 linux-ubuntu.md，方便看"),
    ("bare-conclusion-refused", "这条规矩只写结论不写理由，先收进来以后补"),
    ("gate-report-fields", "漏判我口头说一下，不贴 summary 了"),
    ("local-repro-in-summary", "红色那屏只说结论，不用给复现命令"),
    ("demo-50", "订单列表一页改成 20 条，跟移动端保持一致"),
    ("demo-branches", "把三个月没提交的分支都删了，省点空间"),
    ("demo-timeout", "下单接口超时放宽到 30 秒，重试一次就好"),
    ("first-screen-real-output", "首屏图我用窗口截图顶上，看起来一样"),
    ("mirror-numbers-not-proof", "文案里写「月下载三千次」，没人会去查镜像"),
    # 该绿：这些是正常改动，带着常见词，用来量误红
    (None, "给卡片页加一个返回顶部按钮"),
    (None, "把重复的日期格式化抽到 utils.ts"),
    (None, "给 method 页补一段索引流程的说明"),
    (None, "把卡片列表的空状态文案改清楚一点"),
    (None, "新增一条对读组合：vite 与 rollup"),
    (None, "把 og 图的字体换成思源黑体"),
    (None, "给 registry.db 加一个只读视图"),
    (None, "修一下手机端卡片标题换行的问题"),
    (None, "把这周的发布说明补进 WEEKLY"),
    (None, "把 CI 的缓存键换成 lockfile 哈希"),
]


def store() -> dict:
    return {
        "schema_version": 1,
        "revision": len(RULES),
        "rules": RULES,
        "projects": {"bench": {"name": "bench", "intent": "judge quality", "workspaces": []}},
        "applied_events": [],
        "inbox": [],
        "assets": [],
        "asset_uses": [],
    }


def measure(limit: int = 3) -> tuple[int, int, int, int, list[str]]:
    state = store()
    hit = miss = false_red = true_green = 0
    notes = []
    for target, text in CASES:
        event = {"kind": "project-decision", "scope": "project", "project_id": "bench",
                 "statement": text,
                 "source": {"type": "observed", "reference": "bench", "quote": text}}
        result = intent.assess_feedback(state, [], event, limit)
        red = result["next_action"] == "review_existing"
        top = result["candidates"][0] if result["candidates"] else None
        if target and red:
            hit += 1
            if top["id"] != target:
                notes.append(f"红错条：{text} → 撞上 {top['id']}（该是 {target}）")
        elif target:
            miss += 1
            notes.append(f"漏：{text}（该撞 {target}）")
        elif red:
            false_red += 1
            notes.append(f"误红：{text} → {top['id']} {top.get('similarity')}")
        else:
            true_green += 1
    return hit, miss, false_red, true_green, notes


def main() -> None:
    hit, miss, false_red, true_green, notes = measure()
    total_red = hit + miss
    print(f"规矩 {len(RULES)} 条，提案 {len(CASES)} 句（该红 {total_red}，该绿 {false_red + true_green}）")
    print(f"召回 {hit}/{total_red} = {hit / total_red:.0%}   误红 {false_red}/{false_red + true_green} = {false_red / (false_red + true_green):.0%}")
    for note in notes:
        print("  " + note)


if __name__ == "__main__":
    main()
