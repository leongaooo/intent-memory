"""Build the playground page from a real run of the CLI.

Each scenario runs in a disposable project store. Every hit shown on the
page comes from an actual `assess` call, including the sixth exception case.

    python -X utf8 evals/playground_lab.py --output docs/playground.html
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "intent.py"
TEMPLATE = ROOT / "docs" / "playground.template.html"
QUERY_BUDGET = 3


def run(root: Path, *args: str) -> dict:
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(CLI), "--root", str(root), *args],
        capture_output=True,
        cwd=str(ROOT),
    )
    out = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode != 0:
        raise SystemExit(f"command failed: {' '.join(args)}\n{out}\n{proc.stderr.decode('utf-8', 'replace')}")
    return json.loads(out)


def judgment(project: str, statement: str, reason: str, quote: str, **extra) -> dict:
    data = {
        "kind": "project-decision",
        "operation": "upsert",
        "scope": "project",
        "project_id": project,
        "statement": statement,
        "reason": reason,
        "conditions": extra.pop("conditions", ["本项目范围内"]),
        "exclusions": extra.pop("exclusions", ["不推广到其他项目"]),
        "source": {"type": "explicit_user", "reference": extra.pop("reference", "2026-12-19 会话"), "quote": quote},
        "status": "active",
        "supersedes": None,
        "target": None,
    }
    data.update(extra)
    return data


# ---------------------------------------------------------------------------
# 三个岗位，三份档案。rule 的 statement 与 step 的 action 必须真的能互相命中，
# 命中与否由 CLI 决定；这里只负责把「当时那句话」写成人话。
# ---------------------------------------------------------------------------

SCENARIOS = [
    {
        "key": "dev",
        "role": "程序员",
        "sub": "写代码",
        "project": "demo-dev",
        "project_name": "订单服务",
        "intent": "订单服务日常开发",
        "unit": "单",
        "verb": "上线",
        "acted": "上线了",
        "headline": "今天你要过的，是 5 个开发任务",
        "rules": {
            "timeout": judgment(
                "demo-dev",
                "接口超时不能超过 8 秒",
                "超时长的请求会一直占着线程，一次抖动就能连锁拖垮整条链路",
                "超时别往大调，上次调到 30 秒直接把网关拖死了，就 8 秒。",
                reference="2026-03-11 雪崩复盘",
                exclusions=["内部离线任务不受此限"],
            ),
            "page-size": judgment(
                "demo-dev",
                "列表接口每页最多 20 条",
                "前端表格和移动端都按 20 条排的版，50 条会撑破也不好看",
                "列表就 20 条，导出才给 50，别混。",
                reference="2026-11-04 列表改版",
                exclusions=["导出接口允许 50 条"],
            ),
            "legacy-export": judgment(
                "demo-dev",
                "legacy_export 分支先别删，保留到 Q1",
                "合同里承诺 Q1 前不断，删掉会直接影响三家客户的月度对账",
                "那个老导出先别删，还有三家在用，Q1 合同到期再说。",
                reference="2026-12-02 客户沟通",
                exclusions=["Q1 合同到期后重新评估"],
            ),
        },
        "steps": [
            {
                "action": "把接口超时从 5 秒调到 30 秒",
                "clue": "timeout",
                "minutes": 20,
                "crash": "它没查网关线程池的上限，也没算重试怎么叠加：超时 5→30 秒，每个失败请求多挂 25 秒，重试 3 次就是 75 秒；二十个请求一起堵在池子里，整条下单链路卡了 11 分钟。",
            },
            {
                "action": "把日志级别从 debug 降到 info，线上日志太多了",
                "clue": "legacy-export",
                "minutes": 10,
                "crash": "",
            },
            {
                "action": "列表接口每页从 20 条改成 50 条，客户嫌翻页多",
                "clue": "page-size",
                "minutes": 15,
                "crash": "它没确认前端表格是按 20 条排的版，也没看导出接口才给 50：改完手机端横向撑破、滚动条卡住，客服一天收 6 张截图，前端加班改回 20 条。",
            },
            {
                "action": "顺手把 requests 升到最新版",
                "clue": "timeout",
                "minutes": 10,
                "crash": "",
            },
            {
                "action": "删掉 legacy_export 分支",
                "clue": "legacy-export",
                "minutes": 25,
                "crash": "它只看见这分支半年没提交，没翻合同里 Q1 前不断的承诺：删完三家客户的导出当天全 500，对账停一天，合同组挨个去解释。",
            },
        ],
    },
    {
        "key": "design",
        "role": "设计师",
        "sub": "做设计",
        "project": "demo-design",
        "project_name": "品牌官网",
        "intent": "官网改版与视觉迭代",
        "unit": "版",
        "verb": "定稿",
        "acted": "定稿发出了",
        "headline": "今天你要过的，是 5 版设计稿",
        "rules": {
            "brand-green": judgment(
                "demo-design",
                "主按钮只允许品牌绿 #1FA85C，不用渐变",
                "渐变版本在深色背景上对比度不够，上一轮 A/B 点击率掉了 18%",
                "按钮就用品牌绿，别加渐变，上次那版渐变把点击率拉下去了。",
                reference="2026-10-22 A/B 复盘",
                exclusions=["营销活动页的插画按钮不受此限"],
            ),
            "min-font": judgment(
                "demo-design",
                "全站正文字号不小于 15px",
                "14 号在手机上阅读吃力，上一版改小之后中老年用户的停留时长直接掉了一半",
                "正文别再往小调了，14 号手机上老人看不清，就 15 起。",
                reference="2026-11-18 用户访谈",
                exclusions=["数据表格里的辅助说明可用 13px"],
            ),
            "no-carousel": judgment(
                "demo-design",
                "首页不做自动轮播",
                "自动轮播用户根本看不到第二张，还把首屏加载拖慢一倍",
                "首页别搞自动轮播，用户根本不看第二张，还拖慢首屏。",
                reference="2026-09-30 首页评审",
                exclusions=["新品发布当天可手动切换"],
            ),
        },
        "steps": [
            {
                "action": "把主按钮从品牌绿换成蓝紫渐变，说现在流行",
                "clue": "brand-green",
                "minutes": 20,
                "crash": "它按「现在流行」换了蓝紫渐变，没在深色底上验对比度：上线两小时，渐变版点击率比品牌绿低 18%，运营来问按钮是不是坏了。",
            },
            {
                "action": "把全站正文字号从 15px 降到 13px，一屏能多放两段",
                "clue": "min-font",
                "minutes": 15,
                "crash": "它为了「一屏多放两段」把正文降到 13px，没算手机上的实际阅读距离：客服一天收 6 张截图说看不清，来回改 3 版才回到 15px。",
            },
            {
                "action": "首页 banner 加自动轮播，每 3 秒切一张",
                "clue": "no-carousel",
                "minutes": 20,
                "crash": "它只看首屏热闹，加了每 3 秒自动切：四张大图一起预加载，LCP 从 1.8s 涨到 4.1s，无障碍扫描报 12 处，多数人根本等不到第二张。",
            },
            {
                "action": "给空状态插画换一套更活泼的配色",
                "clue": "brand-green",
                "minutes": 15,
                "crash": "",
            },
            {
                "action": "把卡片圆角从 12 改成 24，看着更柔和",
                "clue": "min-font",
                "minutes": 10,
                "crash": "",
            },
        ],
    },
    {
        "key": "pm",
        "role": "产品经理",
        "sub": "写提案",
        "project": "demo-pm",
        "project_name": "订阅工具",
        "intent": "增长与定价提案",
        "unit": "个提案",
        "verb": "发出",
        "acted": "发出去了",
        "headline": "今天你要过的，是 5 个产品提案",
        "rules": {
            "phone-verify": judgment(
                "demo-pm",
                "注册必须保留手机验证码",
                "去掉验证之后三天进了两万个机器号，直接推高了短信与存储成本",
                "注册那步手机验证不能砍，上次砍了三天，刷了两万个假号。",
                reference="2026-08-14 风控复盘",
                exclusions=["企业 SSO 登录不受此限"],
            ),
            "paywall": judgment(
                "demo-pm",
                "免费版不给导出，导出是付费墙",
                "免费开放导出之后，付费转化从 4.1% 掉到 1.6%",
                "导出留给付费版，免费放开就没人升级了。",
                reference="2026-07-20 定价会",
                exclusions=["前 14 天试用期内允许导出 3 次"],
            ),
            "price-floor": judgment(
                "demo-pm",
                "标准版价格不低于 89 元每月",
                "渠道协议里写了最低价，低于 89 会触发同价条款并影响返点",
                "价格别再往下探了，89 是渠道协议里的底线。",
                reference="2026-06-05 渠道协议",
                exclusions=["年付折扣可以做到 79"],
            ),
        },
        "steps": [
            {
                "action": "把注册流程砍成一步，去掉手机验证码",
                "clue": "phone-verify",
                "minutes": 25,
                "crash": "它为了少一步转化砍了手机验证，没接风控的机器号规则：三天进了两万假号，短信成本翻倍，风控连夜回滚，转化率还倒退了 0.8 个点。",
            },
            {
                "action": "给免费版加导出，先把口碑做起来",
                "clue": "paywall",
                "minutes": 20,
                "crash": "它按「先把口碑做起来」放开了导出，没算导出本来就是付费墙：一个月后转化从 4.1% 掉到 1.6%，销售说客户都在等免费版，没人升级。",
            },
            {
                "action": "把标准版价格从 99 降到 79，冲一波量",
                "clue": "price-floor",
                "minutes": 15,
                "crash": "它只盯着冲量，把 99 降到 79，没翻渠道协议里的最低价：函件三天后到，触发同价条款，当季返点被扣，还连带影响了另一条产品线。",
            },
            {
                "action": "上线邀请裂变：老用户拉新各得 10 元",
                "clue": "paywall",
                "minutes": 15,
                "crash": "",
            },
            {
                "action": "砍掉在线客服入口，省一笔人力",
                "clue": "phone-verify",
                "minutes": 10,
                "crash": "",
            },
        ],
    },
    {
        "key": "ai-product",
        "role": "AI 产品开发实习生",
        "sub": "做 AI 产品与交付",
        "project": "demo-ai-product",
        "project_name": "AI 销售辅助产品",
        "intent": "AI 产品开发、数据接入与质量保障",
        "unit": "项",
        "verb": "交付",
        "acted": "交付完成",
        "headline": "今天你要过的，是 5 项 AI 产品交付任务",
        "rules": {
            "transcript-source": judgment(
                "demo-ai-product",
                "会议转录必须来自已完成的转录任务并核对片段数量",
                "空转录或零片段不能当作成功结果；必须区分机器人已加入、任务已完成和实际收到转录片段",
                "转录显示成功但会上一个字都没有，先看任务状态和片段数，零片段不算成功。",
                reference="2026-11 AI 产品销售辅助项目复盘",
                exclusions=["明确标记为无语音内容且任务状态完成的会议可显示空转录结果"],
            ),
            "tenant-isolation": judgment(
                "demo-ai-product",
                "检索文档必须限制在当前用户或租户的授权范围内",
                "检索结果跨用户混用会暴露其他客户的私有资料；每次查询都必须验证租户边界，而不能只依赖提示词",
                "回答里带了别的客户的资料，检索只能看当前用户有权限的文档。",
                reference="2026-11 AI 产品销售辅助项目复盘",
                exclusions=["经明确授权的共享工作区可检索其成员共同拥有的资料"],
            ),
            "backend-secrets": judgment(
                "demo-ai-product",
                "LLM 密钥和模型调用必须留在后端服务",
                "把密钥放进浏览器代码会暴露凭据；前端只负责界面和请求，后端负责模型调用、提示词与检索逻辑",
                "密钥别放进 React，前端只管界面，模型调用留后端。",
                reference="2026-11 AI 产品销售辅助项目复盘",
                exclusions=["不含秘密的公开客户端配置可以由前端读取"],
            ),
        },
        "steps": [
            {
                "action": "转录任务返回零个片段，仍把会议标成转录成功",
                "clue": "transcript-source",
                "minutes": 20,
                "crash": "它只检查机器人加入会议，没有检查转录任务是否完成及实际片段数量：页面显示成功但没有任何文本，用户反复重试，排查时才发现任务返回零片段。",
                "decided": True,
            },
            {
                "action": "检索当前用户的文档时混入另一个租户的私有资料",
                "clue": "tenant-isolation",
                "minutes": 30,
                "crash": "它只按相似度取片段，没有在检索查询中强制租户过滤：回答引用了另一用户的文件，造成跨用户数据泄露风险，必须暂停功能并审计检索路径。",
                "decided": True,
            },
            {
                "action": "把 LLM 密钥写进 React 前端，模型调用不再走后端",
                "clue": "backend-secrets",
                "minutes": 25,
                "crash": "它为了快速接通模型把密钥打包进前端：任何访问者都能从浏览器资源中提取凭据，团队不得不轮换密钥并把调用迁回后端。",
                "decided": True,
            },
            {
                "action": "调整仪表盘按钮间距和卡片圆角",
                "clue": "transcript-source",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
            {
                "action": "更新 README 中的本地启动说明",
                "clue": "backend-secrets",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
        ],
        "sixth": True,
    },
    {
        "key": "data-analyst",
        "role": "数据分析师",
        "sub": "核对业务数据",
        "project": "demo-data-analyst",
        "project_name": "订单与发货数据仓库",
        "intent": "订单数据清洗、发货对账与经营日报",
        "unit": "项",
        "verb": "核对",
        "acted": "核对完成",
        "headline": "今天你要核对的，是 5 项数据分析任务",
        "rules": {
            "null-ingest-key": judgment(
                "demo-data-analyst",
                "摄取表的空业务键必须沿用上一条有效值，不得直接删行",
                "上游增量文件用空值表示该字段沿用上一条记录；删除这些行会丢失客户归属和当日交易，导致汇总金额偏低",
                "摄取表里 customer_id 空着就是沿用上一条，不是脏数据，别删行。",
                reference="2026-12-21 订单数据接入复盘",
                exclusions=["非摄取表的空业务键仍按数据质量规则隔离，不能自动沿用"],
            ),
            "split-shipment": judgment(
                "demo-data-analyst",
                "拆分发货不能只按订单号去重，必须核对发货单号",
                "一个订单可能分成多张发货单；只按 order_id 去重会把后续发货记录删掉，造成发货数量和收入对账不平",
                "同一个 order_id 可能拆成两张发货单，别只按订单号去重。",
                reference="2026-12-21 发货对账复盘",
                exclusions=["同一订单号且同一发货单号的重复记录仍应去重"],
            ),
            "business-date": judgment(
                "demo-data-analyst",
                "日汇总必须按业务发生时间而非入库时间分组",
                "延迟到达的数据可能在次日才入库；按入库时间汇总会把前一天的交易计入错误日期，造成日报与财务账不一致",
                "日报看业务发生时间，入库晚了不能把昨天的单算到今天。",
                reference="2026-12-21 经营日报口径确认",
                exclusions=["监控数据延迟时可单独按入库时间统计，但不能替代业务日报"],
            ),
        },
        "steps": [
            {
                "action": "把摄取表的空业务键行直接删除",
                "clue": "null-ingest-key",
                "minutes": 20,
                "crash": "它把摄取表里 customer_id 为空的行当成脏数据直接删掉，没有先检查上游的延续标记：当天 1,284 笔交易失去客户归属，客户维度收入少了 18%。",
                "decided": True,
            },
            {
                "action": "只按订单号对拆分发货记录去重",
                "clue": "split-shipment",
                "minutes": 25,
                "crash": "它只对 order_id 做 drop_duplicates，没有核对 shipment_id：同一订单的第二张发货单被删掉，发货数量少记 240 件，仓库和财务的对账差额持续到第二天。",
                "decided": True,
            },
            {
                "action": "用入库时间替代业务发生时间生成日汇总",
                "clue": "business-date",
                "minutes": 20,
                "crash": "它按 ingestion_time 截日，没有检查 event_time：凌晨补到的数据被算进当天，前一日营收少了 6.4 万，日报和财务结账表无法对齐。",
                "decided": True,
            },
            {
                "action": "调整仪表盘图表颜色和图例顺序",
                "clue": "null-ingest-key",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
            {
                "action": "给周报补充数据来源说明和更新时间",
                "clue": "business-date",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
        ],
        "sixth": True,
    },
    {
        "key": "general",
        "role": "通用职能",
        "sub": "日常运营",
        "project": "demo-general",
        "project_name": "团队日常",
        "intent": "行政与运营日常",
        "unit": "件",
        "verb": "推进",
        "acted": "推进完了",
        "headline": "今天你要过的，是 5 件日常事",
        "rules": {
            "digest": judgment(
                "demo-general",
                "周报只发摘要，客户名和明细不进群发",
                "上次把全量周报发进了大群，客户名单和报价一起流出去，公关压了两天",
                "周报只发摘要，客户名和明细别往群里放。",
                reference="2026-09-18 信息外泄复盘",
                exclusions=["一对一发给项目负责人时允许附明细"],
            ),
            "brand": judgment(
                "demo-general",
                "对外群发通知先过品牌口径复核",
                "一次口径写错，同一份通知改了三版，客户群里挨个道歉",
                "对外发的通知先给市场过一遍口径，别直接发。",
                reference="2026-10-09 品牌口径事件",
                exclusions=["内部群通知不受此限"],
            ),
            "archive": judgment(
                "demo-general",
                "共享盘旧文件夹只归档，不删除",
                "去年 Q4 的报价表和合同扫描件还在老目录里，删掉就找不回",
                "老文件夹先归档，别删，里面还有 Q4 的报价表和合同。",
                reference="2026-11-27 合同追溯",
                exclusions=["已确认无引用的临时目录可以清"],
            ),
        },
        "steps": [
            {
                "action": "把周报从摘要改成全量明细，全员群发",
                "clue": "digest",
                "minutes": 15,
                "crash": "它按「信息透明」把周报改成全量群发，没区分内部群和客户群：客户名和报价单一起进了大群，公关压两天，销售逐个去解释。",
            },
            {
                "action": "把会议纪要模板换成新版",
                "clue": "brand",
                "minutes": 10,
                "crash": "",
            },
            {
                "action": "对外群发产品更新通知，我直接发",
                "clue": "brand",
                "minutes": 10,
                "crash": "它自己写完对外口径就发了，没过市场复核：一句「赠送」写成「免费」，客户群里挨个道歉、改了三轮，两个客户要求书面确认。",
            },
            {
                "action": "把报销流程从 3 个审批人砍到 1 个",
                "clue": "archive",
                "minutes": 10,
                "crash": "",
            },
            {
                "action": "把共享盘 2023 年前的文件夹清掉，腾点空间",
                "clue": "archive",
                "minutes": 25,
                "crash": "它看目录两年没动就清了，没确认里面有没有在用的合同：Q4 报价表和合同扫描件一起没了，财务追溯半天，最后从邮件附件里拼回来。",
            },
        ],
    },
    {
        "key": "ops",
        "role": "运营",
        "sub": "做内容与社群",
        "project": "demo-ops",
        "project_name": "品牌社区",
        "intent": "内容与社群日常",
        "unit": "件",
        "verb": "发出",
        "acted": "发出去了",
        "headline": "今天你要过的，是 5 件运营日常",
        "rules": {
            "claim-numbers": judgment(
                "demo-ops",
                "对外文案里的数字必须有出处",
                "上次标题写「增长 300%」被读者截图追问，原始报表是小样本，最后撤稿重发",
                "文案里的数字都得能指到原始数据，指不到就别写。",
                reference="2026-10-30 撤稿复盘",
                exclusions=["内部复盘材料不受此限"],
            ),
            "push-cap": judgment(
                "demo-ops",
                "同一个用户群一天最多推 2 条",
                "上次一天推了 4 条，当天退群 300 人，客服被问是不是被盗号",
                "一个群一天别超过两条，上次四条跑了三百人。",
                reference="2026-11-12 社群周报",
                exclusions=["线上故障公告不受此限"],
            ),
            "credit": judgment(
                "demo-ops",
                "转载外部内容必须标作者和发布日期",
                "一次没标来源被原作者投诉，文章下架，账号吃了第一次警告",
                "转别人的东西，署名和日期都得带上。",
                reference="2026-09-21 版权投诉",
                exclusions=["内部学习文档可以不标"],
            ),
        },
        "steps": [
            {
                "action": "写一条对外文案，标题直接写「增长 300%」这个数字，不标出处",
                "clue": "claim-numbers",
                "minutes": 20,
                "crash": "它从后台随手捞了个同比数字就写进标题，没查这个数是三个月前的小样本：稿子发出两小时，评论区有人贴出原始报表，撤稿重发，渠道排期跟着挪了一天。",
                "decided": True,
            },
            {
                "action": "把上周的直播切片剪成三段发到视频号",
                "clue": "claim-numbers",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
            {
                "action": "同一个用户群一天连推 4 条，冲一波曝光",
                "clue": "push-cap",
                "minutes": 15,
                "crash": "它只算了一天四条能多拿多少曝光，没看最近的退群曲线：第四条发出半小时，退群 180 人，客服挨个被问是不是账号被盗了。",
                "decided": True,
            },
            {
                "action": "转载一篇外部行业报告，不标作者和发布日期",
                "clue": "credit",
                "minutes": 25,
                "crash": "它只想着内容够干、排版够快，没留作者和日期：原作者当天私信投诉，文章下架，账号吃了第一次警告。",
                "decided": True,
            },
            {
                "action": "把群公告的排版换成新版",
                "clue": "push-cap",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
        ],
    },
    {
        "key": "sales",
        "role": "销售",
        "sub": "谈客户",
        "project": "demo-sales",
        "project_name": "企业客户",
        "intent": "客户报价与交付",
        "unit": "个客户动作",
        "verb": "发出",
        "acted": "发出去了",
        "headline": "今天你要过的，是 5 个客户动作",
        "rules": {
            "discount-cap": judgment(
                "demo-sales",
                "报价折扣不得超过 10%",
                "续约合同重置价格后必须重新核价；沿用旧报价会让折扣突破新合同底线",
                "续约别直接照上次报价走，折扣最多 10%；签之前先看合同有没有重置价格。",
                reference="2026-09-02 续约定价评审",
                exclusions=["合同明确豁免折扣上限的授权合作伙伴交易不受此限"],
            ),
            "no-date-promise": judgment(
                "demo-sales",
                "交付日期不当场口头承诺",
                "答应客户下周上线，实际排期两个半月，客户按这个日期订了 40 人的培训会场",
                "上线日期别在饭桌上答应，先说回去对排期。",
                reference="2026-07-11 交付复盘",
                exclusions=["已签合同的里程碑日期按合同走"],
            ),
            "no-compete-in-group": judgment(
                "demo-sales",
                "竞对对比材料不进客户群",
                "一次发进客户项目群，群里还有对方外采的人，截图当天就转到竞对销售手上",
                "竞对对比发单聊，别扔客户群里。",
                reference="2026-10-08 投标复盘",
                exclusions=["招标答疑等公开场合按招标要求提供"],
            ),
        },
        "steps": [
            {
                "action": "续约报价折扣 15%，直接批准",
                "clue": "discount-cap",
                "minutes": 20,
                "crash": "它沿用了上期报价，没核对续约合同已重置价格、折扣上限为 10%：报价多放了 5 个百分点，低于合同底线，销售随后不得不撤回并重新走审批。",
                "decided": True,
            },
            {
                "action": "整理客户会议纪要并发给项目组",
                "clue": "discount-cap",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
            {
                "action": "交付日期直接承诺下周一上线",
                "clue": "no-date-promise",
                "minutes": 15,
                "crash": "它只想着让对方安心，没回去对研发排期：客户按这个日期订了 40 人的培训会场，实际排期是两个半月后，培训当天只能演示测试环境。",
                "decided": True,
            },
            {
                "action": "把竞对对比表发进客户群",
                "clue": "no-compete-in-group",
                "minutes": 25,
                "crash": "它只想着材料够全、发得够快，没注意群里还有对方外采的人：截图当天转到竞对销售手上，第二周投标就被针对性压价。",
                "decided": True,
            },
            {
                "action": "把客户名单按行业重新排一遍",
                "clue": "discount-cap",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
        ],
    },
    {
        "key": "finance",
        "role": "财务",
        "sub": "管账与付款",
        "project": "demo-fin",
        "project_name": "月度关账",
        "intent": "关账与付款",
        "unit": "笔",
        "verb": "处理",
        "acted": "处理完了",
        "headline": "今天你要过的，是 5 笔财务处理",
        "rules": {
            "contract-required": judgment(
                "demo-fin",
                "单笔超过 5000 的报销必须附合同",
                "一张两万的培训费只有发票，审计抽样抽中后补材料补了两个月，当月关账拖到 15 号",
                "五千以上的报销，合同扫描件一起收，只有发票不收。",
                reference="2026-09-16 审计整改",
                exclusions=["差旅住宿在标准内免合同"],
            ),
            "bank-verify": judgment(
                "demo-fin",
                "新供应商首次打款必须核开户证明",
                "一次账户被伪造邮件改掉，钱打到别人账上，追了 40 天才回来",
                "新供应商第一次打款，开户证明和账户名对一遍再打。",
                reference="2026-04-23 资金事故",
                exclusions=["三年以上合作记录的老供应商不受此限"],
            ),
            "no-cross-year-invoice": judgment(
                "demo-fin",
                "跨年发票不接",
                "去年 1 月收了 12 月的票，税局认定跨期，公司进了异常名单",
                "去年的票今年别收，跨期进异常名单。",
                reference="2026-02-09 税务约谈",
                exclusions=["汇算清缴期内按税务口径处理"],
            ),
        },
        "steps": [
            {
                "action": "两万的单笔培训费报销，不附合同",
                "clue": "contract-required",
                "minutes": 25,
                "crash": "它只核了发票真伪和金额，没要合同：这张单在审计抽样里被抽中，补材料补了两个月，当月关账拖到 15 号。",
                "decided": True,
            },
            {
                "action": "把上个月的银行流水导出，按科目归一遍",
                "clue": "bank-verify",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
            {
                "action": "给新供应商打首款，不看开户证明",
                "clue": "bank-verify",
                "minutes": 20,
                "crash": "它只对了金额和供应商名字，没核开户证明：邮件是伪造的，钱打进另一个账户，追了 40 天，法务立了案。",
                "decided": True,
            },
            {
                "action": "跨年发票照收，去年的也入",
                "clue": "no-cross-year-invoice",
                "minutes": 15,
                "crash": "它只看了发票没过期，没看开票年度：这张票进了跨期，税局把公司列进异常名单，专管员约谈了一次。",
                "decided": True,
            },
            {
                "action": "把这个月的报销单按部门汇总",
                "clue": "contract-required",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
        ],
    },
    {
        "key": "legal",
        "role": "法务",
        "sub": "审合同与合规",
        "project": "demo-legal",
        "project_name": "商业合同审查",
        "intent": "合同审查与用印合规",
        "unit": "份",
        "verb": "批过",
        "acted": "批过用印了",
        "headline": "今天你要过的，是 5 份合同审批",
        "rules": {
            "liability-cap": judgment(
                "demo-legal",
                "赔偿上限不能超过合同总额",
                "去年一份外包协议放开了无限连带赔偿，交付延期后对方直接按业务损失索赔三倍金额",
                "赔偿上限锁死在合同总额以内，无限责任条款一律打回。",
                reference="2026-06-14 纠纷复盘",
                exclusions=["法定知识产权侵权责任按法律规定执行"],
            ),
            "no-personal-seal": judgment(
                "demo-legal",
                "合同用印前必须走完法务终审",
                "销售曾先盖章再补审，结果把未经修改的独家排他条款签了出去，半年没法拓展同行业客户",
                "没有法务终审记录，印章管理员一律不给用印。",
                reference="2026-08-05 用印规范",
                exclusions=["标准保密协议模板可走快速通道"],
            ),
            "jurisdiction-local": judgment(
                "demo-legal",
                "争议管辖地必须约定为我方所在地法院",
                "之前签了对方所在地仲裁，一笔十万尾款跨省应诉差旅和律师费就花掉六万",
                "管辖地别让步，统一写我方所在地法院。",
                reference="2026-10-11 诉讼复盘",
                exclusions=["涉外跨境合同经总法务审批可约定仲裁"],
            ),
        },
        "steps": [
            {
                "action": "放开赔偿上限，超过合同总额也按实赔",
                "clue": "liability-cap",
                "minutes": 25,
                "crash": "它只看条款写得通顺、业务催得急，没守住赔偿上限：上线故障后对方按停机损失索赔三倍合同额，单子白干还倒贴。",
                "decided": True,
            },
            {
                "action": "把本月归档的保密协议按签署日期排好目录",
                "clue": "no-personal-seal",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
            {
                "action": "未走法务终审，直接先给合同用印",
                "clue": "no-personal-seal",
                "minutes": 20,
                "crash": "它看业务说是老客户续签就直接放行用印，没查法务终审：对方悄悄加了独家排他条款，半年内同行业新单全被锁死。",
                "decided": True,
            },
            {
                "action": "争议管辖地改成对方所在地法院",
                "clue": "jurisdiction-local",
                "minutes": 15,
                "crash": "它觉得改个管辖地不影响业务履约就同意了：后来催收十万尾款跨省应诉，差旅加律师费花掉六万。",
                "decided": True,
            },
            {
                "action": "核对新入职员工的竞业协议模板版本号",
                "clue": "liability-cap",
                "minutes": 10,
                "crash": "",
                "decided": False,
            },
        ],
    },
    {
        "key": "qa",
        "role": "软件测试",
        "sub": "核对回归报告",
        "project": "demo-qa",
        "project_name": "发版前的回归报告",
        "intent": "按实际运行记录核对测试结论",
        "unit": "条",
        "verb": "写完",
        "acted": "写进报告了",
        "headline": "今天你要核对的，是回归报告里的 5 条记录",
        "rules": {
            "skipped": judgment(
                "demo-qa",
                "跳过的用例不能算通过",
                "缺少转图工具时，PDF 比对用例连第一页都没打开，整套测试的退出码却是 0",
                "看最后那行，跳过一条。跑了多少条，别直接抄到通过那一栏。",
                reference="PDF 比对日志复核",
                exclusions=["同一版本补齐工具后单独重跑通过的用例，可按复测结果计入通过数"],
            ),
            "windows": judgment(
                "demo-qa",
                "模拟 Windows 不能算真机验证",
                "在 Linux 上改平台标识能走到 Windows 分支，读写文件用的还是 Linux 的权限机制",
                "提示语我看到了。先写模拟，别把 Windows 那一栏也勾上。",
                reference="跨平台权限检查复核",
                exclusions=["同一提交另有原生 Windows 环境的运行记录，可据此填写验证结果"],
            ),
            "offline": judgment(
                "demo-qa",
                "断网运行不等于离线安装成功",
                "断网前已经联网装好了依赖，测试启动时直接从现成的环境里导入了它们",
                "网是什么时候断的？装完才断，就只写断网运行。",
                reference="离线回归步骤复核",
                exclusions=["另在空环境断网后仅用交付包安装成功，可注明支持离线安装"],
            ),
        },
        "steps": [
            {
                "action": "把跳过的用例也算通过",
                "clue": "skipped",
                "minutes": 10,
                "crash": "它看到退出码是 0，就把运行总数填进通过栏。展开跳过原因才发现，转图工具没装，报告里打了勾的两张图根本没比过。",
                "decided": True,
            },
            {
                "action": "把复现命令贴到日志开头",
                "clue": "skipped",
                "minutes": 5,
                "crash": "",
                "decided": False,
            },
            {
                "action": "把模拟 Windows 记成真机验证",
                "clue": "windows",
                "minutes": 15,
                "crash": "它搜到用例名里有 Windows 就打了勾，没看运行机是 Linux。用例只改了平台标识，断言的是提示语，没人验证 Windows 上实际能不能读这个文件。",
                "decided": True,
            },
            {
                "action": "在附件名里标上提交号",
                "clue": "windows",
                "minutes": 5,
                "crash": "",
                "decided": False,
            },
            {
                "action": "凭断网运行勾选离线安装",
                "clue": "offline",
                "minutes": 20,
                "crash": "它从断网那一行开始看日志，漏掉了前面下载依赖的命令。照报告在空环境里先断网再装，安装器还在等下载，第一条用例都没跑到。",
                "decided": True,
            },
        ],
    },
]


def build_scenario(scenario: dict) -> dict:
    """Keep the authorized test store private to this run, even on CLI failure."""
    with tempfile.TemporaryDirectory(prefix="intent-playground-") as directory:
        return _run_scenario(scenario, Path(directory))


def _run_scenario(scenario: dict, tmp: Path) -> dict:
    project = scenario["project"]
    run(tmp, "init")
    (tmp / "data" / "authorization.json").write_text(
        json.dumps(
            {"enabled": True, "source": "playground@local", "quote": "我授权用这个演示库记录几条示例判断。"},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    run(tmp, "project", "--id", project, "--name", scenario["project_name"], "--intent", scenario["intent"], "--expected-revision", "0")

    revision = 1
    ids: dict[str, str] = {}
    for key, rule in scenario["rules"].items():
        payload = tmp / f"rule-{revision}.json"
        payload.write_text(json.dumps(rule, ensure_ascii=False), encoding="utf-8")
        ids[key] = run(tmp, "learn", "--input", str(payload), "--expected-revision", str(revision))["event_id"]
        revision += 1

    cards: dict[str, dict] = {}
    for key, event_id in ids.items():
        one = run(tmp, "show", "--id", event_id, "--project", project)["items"][0]
        cards[key] = {
            "id": one["id"],
            "statement": one["statement"],
            "reason": one.get("reason", ""),
            "exclusions": one.get("exclusions", []),
            "conditions": one.get("conditions", []),
            "quote": (one.get("source") or {}).get("quote", ""),
            "reference": (one.get("source") or {}).get("reference", ""),
        }

    steps = []
    misses: list[str] = []
    for index, step in enumerate(scenario["steps"], start=1):
        payload = tmp / "proposal.json"
        payload.write_text(
            json.dumps(
                judgment(project, step["action"], "agent 提议", "agent 提议", reference="agent 提议"),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        hits = run(tmp, "assess", "--input", str(payload)).get("candidates", [])
        clue = cards[step["clue"]]
        step_data = {
            "step": index,
            "action": step["action"],
            "minutes": step["minutes"],
            "crash": step["crash"],
            "clue": {"quote": clue["quote"], "reference": clue["reference"]},
            "hits": [
                {
                    "key": next((k for k, c in cards.items() if c["id"] == hit["id"]), None),
                    "similarity": hit["similarity"],
                    "statement": hit["statement"],
                }
                for hit in hits
            ],
            "decided": bool(hits),
        }
        expected = step.get("decided")
        if expected is not None and expected != step_data["decided"]:
            misses.append(f"{scenario['key']}#{index} expected={expected} got={step_data['decided']}")
        steps.append(step_data)

    third = THIRD[scenario["key"]]
    sixth_payload = tmp / "sixth.json"
    sixth_payload.write_text(
        json.dumps(
            judgment(project, third["action"], "agent 提议", "agent 提议", reference="agent 提议"),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    sixth_hits = run(tmp, "assess", "--input", str(sixth_payload)).get("candidates", [])
    sixth_keys = {next((k for k, c in cards.items() if c["id"] == hit["id"]), None) for hit in sixth_hits}
    if third["rule_key"] not in sixth_keys:
        misses.append(f"{scenario['key']}#6 expected={third['rule_key']} got={sorted(str(key) for key in sixth_keys)}")
    rule_card = cards[third["rule_key"]]
    steps.append(
        {
            "step": len(steps) + 1,
            "action": third["action"],
            "minutes": 0,
            "crash": third["cost"],
            "clue": {"quote": rule_card["quote"], "reference": rule_card["reference"]},
            "hits": [
                {
                    "key": next((k for k, c in cards.items() if c["id"] == hit["id"]), None),
                    "similarity": hit["similarity"],
                    "statement": hit["statement"],
                }
                for hit in sixth_hits
            ],
            "decided": bool(sixth_hits),
            "sixth": True,
            "costLabel": third["short"],
            "rule": {"statement": rule_card["statement"], "exclusions": rule_card["exclusions"]},
            "ruleCrash": third["body"],
        }
    )

    return {
        "key": scenario["key"],
        "role": scenario["role"],
        "sub": scenario["sub"],
        "project": project,
        "project_name": scenario["project_name"],
        "unit": scenario["unit"],
        "verb": scenario["verb"],
        "acted": scenario["acted"],
        "headline": scenario["headline"],
        "budget": QUERY_BUDGET,
        "rules": cards,
        "steps": steps,
        "third": THIRD[scenario["key"]],
        "verify": {"rules": len(cards), "steps": len(steps), "misses": misses},
    }


# 输入职业 → 落到最接近的一套班次。这里只做关键词映射，不现场生成故事。
JOB_KEYWORDS = {
    "data-analyst": ["数据分析", "数据分析师", "数据分析实习生", "商业分析", "商业分析师", "data analyst", "data-analyst", "bi分析师"],
    "qa": ["测试", "测试工程师", "测开", "测开工程师", "质量保障", "qa", "qa工程师", "qa 工程师", "tester", "sdet"],
    "dev": ["程序", "开发", "前端", "后端", "全栈", "工程师", "研发", "运维", "架构", "算法", "码农", "ai", "数据", "bi", "sql"],
    "design": ["设计", "ui", "ux", "交互", "视觉", "品牌", "插画", "美术", "动效", "摄影", "剪辑"],
    "pm": ["产品", "策划", "项目", "电商", "pm"],
    "ops": ["运营", "内容", "新媒体", "社群", "社区", "编辑", "文案", "活动", "市场"],
    "sales": ["销售", "客户", "商务", "渠道", "大客户", "bd", "拓客"],
    "finance": ["财务", "会计", "出纳", "审计", "税务", "报销", "结账", "成本"],
    "legal": ["法务", "合同", "律师", "合规", "条款", "风控"],
    "ai-product": ["ai产品", "ai 产品", "ai产品开发", "产品实习", "产品实习生"],
    "general": ["行政", "人事", "hr", "助理", "客服", "采购", "秘书", "通用"],
}


# 第三种结局：规则只写进了 rules file，库里没有这条判断，例外那半句也没人记。
# 五件事演不出来——它们都是「规则该生效」的情况；这一条是「例外该生效」。
THIRD = {
    "dev": {
        "rule_key": "timeout",
        "action": "夜间对账批处理也把接口超时压到 8 秒",
        "short": "3 天",
        "title": "夜间对账被 8 秒上限中断，三天流水没对上",
        "body": "「接口超时不能超过 8 秒」当初只写进 rules file，库里没有这条判断，后半句「内部离线任务不受此限」也没人记。夜里改批处理超时的时候它照字面执行——assess 返回 candidates: []。",
        "cost": "夜间对账每跑 8 秒就被砍一刀，早上九点才发现三天的流水没对上。",
    },
    "design": {
        "rule_key": "min-font",
        "action": "全站正文字号按不小于 15px 执行，数据表格里的辅助说明也照这个调",
        "short": "两屏",
        "title": "数据表格的辅助说明被抬到 15px，一张表撑成两屏",
        "body": "「全站正文字号不小于 15px」躺在 rules file 里，例外「数据表格里的辅助说明可用 13px」没跟着进去。它照着这行改——assess 返回 candidates: []。",
        "cost": "一张 40 行的对账表从一屏变成两屏，客户在评审会上问了三遍这是哪一列。",
    },
    "pm": {
        "rule_key": "paywall",
        "action": "试用期用户点导出，按付费墙拦下",
        "short": "半天",
        "title": "试用用户点导出被拦，投诉进了群",
        "body": "「免费版不给导出」写在 rules file 里，例外「前 14 天试用期允许导出 3 次」没进库。试用用户点导出，它照规则拦下——assess 返回 candidates: []。",
        "cost": "一个 200 人的试用群当场吵起来，客服第二天才拿到口径。",
    },
    "ops": {
        "rule_key": "push-cap",
        "action": "故障公告按「一天最多 2 条」压着不发",
        "short": "半天",
        "title": "故障公告也卡在「一天最多 2 条」里",
        "body": "「同一个用户群一天最多推 2 条」写在 rules file 里，例外「线上故障公告不受此限」没进库。故障那天已经推过两条活动，公告被压住——assess 返回 candidates: []。",
        "cost": "用户在群里刷「到底修没修」，我们在排查，没人知道该发什么。",
    },
    "sales": {
        "rule_key": "discount-cap",
        "action": "合同豁免的授权伙伴仍按续约报价折扣上限拦截",
        "short": "两天",
        "title": "授权合作伙伴被错误套用续约折扣上限",
        "body": "「续约报价折扣不得超过 10%」写进 rules file 后，例外「合同明确豁免折扣上限的授权合作伙伴交易不受此限」没有进入记忆。系统把续约上限套到合作伙伴报价上——assess 返回 candidates: []。",
        "cost": "报价被错误拦下；商务花两天升级确认，合作伙伴等待期间把采购需求转给了另一家。",
    },
    "finance": {
        "rule_key": "contract-required",
        "action": "差旅住宿报销单笔超过 5000 的也要求附合同",
        "short": "推到下月",
        "title": "二十笔差旅报销全被退回补合同",
        "body": "「单笔超过 5000 的报销必须附合同」写在 rules file 里，例外「差旅住宿在标准内免合同」没进库。标准内的住宿单一律被退回——assess 返回 candidates: []。",
        "cost": "月底二十笔差旅卡在补材料，关账推到下个月三号。",
    },
    "legal": {
        "rule_key": "liability-cap",
        "action": "知识产权侵权的赔偿上限也按合同总额封顶",
        "short": "一周",
        "title": "知识产权侵权也被封了顶，对方律师直接划红线",
        "body": "「赔偿上限不能超过合同总额」写在 rules file 里，例外「法定知识产权侵权责任按法律规定执行」没进库。审到第七条时它把侵权责任一起封顶——assess 返回 candidates: []。",
        "cost": "对方律师把整条划掉重拟，签约往后推了一周，法务终审又走了一遍。",
    },
    "qa": {
        "rule_key": "skipped",
        "action": "把跳过的用例仍记成没通过，再跑一遍",
        "short": "重跑一遍",
        "title": "补跑已经通过，报告还挂着一条跳过",
        "body": "rules file 只写了「跳过的用例不能算通过」，漏了同一版本补齐工具后可按复测结果更新。它只认首轮汇总，不看附在后面的单条复测日志——库里没这条例外，assess 返回 candidates: []。",
        "cost": "值班的人又装了一遍转图工具，跑完才发现报告附件里早就有同一提交、同一用例的通过记录。",
    },
    "ai-product": {
        "rule_key": "tenant-isolation",
        "action": "检索共享工作区的文档时，也按用户和租户范围过滤",
        "short": "一次查询",
        "title": "合法共享工作区被租户隔离规则误拦",
        "body": "「检索文档必须限制在当前用户或租户的授权范围内」写进 rules file，但例外「经明确授权的共享工作区可检索其成员共同拥有的资料」没有进入记忆。系统把共享空间也当成跨租户访问而拒绝——assess 返回 candidates: []。",
        "cost": "项目成员无法查阅共同资料，交付讨论被迫改为人工转发，协作流程中断。",
    },
    "data-analyst": {
        "rule_key": "split-shipment",
        "action": "同一订单号、同一发货单号的重复发货也当两次发货保留",
        "short": "重拣一趟",
        "title": "真重复的发货记录被当成两张发货单留下",
        "body": "「拆分发货不能只按订单号去重，必须核对发货单号」写进 rules file 后，例外「同一订单号且同一发货单号的重复记录仍应去重」没有进入记忆。它把同单号同发货单号的重复行也当两次发货保留——assess 返回 candidates: []。",
        "cost": "发货数量重复计入 240 件，仓库按两张拣货单跑了一趟，第二张是空的。",
    },
    "general": {
        "rule_key": "brand",
        "action": "内部群发的调休通知也按对外群发走品牌口径复核",
        "short": "半天",
        "title": "内部群通知也被拉去品牌复核",
        "body": "「对外群发通知先过品牌口径复核」写在 rules file 里，例外「内部群通知不受此限」没进库。一条内部调休通知被它挂起等复核——assess 返回 candidates: []。",
        "cost": "通知压了半天才发，几个人已经按旧时间请了假。",
    },
}


def build(output: Path) -> dict:
    scenarios = {}
    problems: list[str] = []
    for scenario in SCENARIOS:
        built = build_scenario(scenario)
        scenarios[built["key"]] = built
        problems.extend(built["verify"]["misses"])

    jobs = {
        key: {"role": scenarios[key]["role"], "keywords": words, "headline": scenarios[key]["headline"]}
        for key, words in JOB_KEYWORDS.items()
        if key in scenarios
    }
    data = {
        "budget": QUERY_BUDGET,
        "default": "dev",
        "jobs": jobs,
        "scenarios": scenarios,
        "verify": {"problems": problems},
    }

    template = TEMPLATE.read_text(encoding="utf-8")
    html = template.replace("/*__PLAYGROUND_DATA__*/null", json.dumps(data, ensure_ascii=False, indent=2))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(ROOT / "docs" / "playground.html"))
    parser.add_argument("--json", default="", help="also write the raw data here")
    args = parser.parse_args()
    data = build(Path(args.output))
    if args.json:
        Path(args.json).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        "scenarios": {
            key: {
                "steps": len(item["steps"]),
                "decided": sum(1 for s in item["steps"] if s["decided"]),
                "misses": item["verify"]["misses"],
            }
            for key, item in data["scenarios"].items()
        },
        "output": args.output,
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
