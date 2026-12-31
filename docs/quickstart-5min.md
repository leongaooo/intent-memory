# 5 分钟：从空库到「结论 可用」（0.7.37 实测，照抄就能通）

安装最新版：`pipx install intent-memory`。更早版本（0.7.4 ~ 0.7.11）的步骤、revision 号、四行表与此相同，只是屏幕上的提示语在变；这一页是拿 0.7.37 在 Windows / Python 3.13 上一条条跑出来的，命令与输出都是原样抄的。全程只写你自己的目录，不动仓库。

```bash
# 1. 建库（revision 0；写入默认是关的，别当成装坏了）
intent init

# 2. 打开写权限（原话要真，这是后面所有判断的来源；这一步不占 revision）
intent authorize --source "2026-12-25 的对话" --quote "以后订单列表就按 50 条"

# 3. 登记当前目录为一个项目（--workspace 写这个目录的绝对路径）
intent project --id my-repo --name my-repo --intent "这个目录要解决什么" --workspace "$(pwd)"

# 4. 学第一条判断（登记项目后 revision 是 1，从 check 里抄）
intent learn --input 学习模板.json --expected-revision 1

# 5. 看结论（要给人看的四行表一定加 --text）
intent check --text
```

走到这里应看到（0.7.37 原样输出）：

```
库    通过    1 条，revision 2
项目   通过    my-repo → /…/你的目录
钩子   通过    能输出 2 行判断
技能   通过    …，0.7.37（本机 0.7.37）
结论   可用：库、项目、钩子都通了
下一步  让它在 PR 上拦一次：intent check --workflow
```

技能行不影响结论（只用 MCP 的宿主本来就不装技能）；「版本落后」只是说本机那份技能文档是旧的，要更新就 `intent install-skill`。

## 四个会把人带偏的坑（0.7.37 实测）

1. **`expected-revision` 只能从 `intent check` 里抄**：`init` 是 0、`authorize` 不占号（还是 0）、登记项目变 1、学会一条变 2。随手写大一号就回「库的 revision 已经是 N，你这次带的是 M」，什么都不写。`project` 这一步现在不用带 `--expected-revision`，带了也对。
2. **`learn` 的 JSON 少一个字段就报一个错**，按顺序是 `statement` → `reason` → `conditions` → `exclusions` → `source.reference`（另有 `source.quote`）。`exception / reversal / acceptance` 可省。
3. **钩子只贴 `status=active` 且 `source.type=explicit_user` 的判断**。模板里这两处不改，`check` 就说钩子没输出——本页的模板已经填成 `active`。
4. **`learn --example` 直接打印第一份判断的模板**（`> first-rule.json` 存盘）；字段照本页下面那份填，`project_id` 和 `source.quote` 换成你自己的。

## 版本与退出码（0.7.37）

- 看版本：`intent --version` → `intent-memory 0.7.37`（0.7.3 起有）。
- 第一次 `check` 必然 `结论 不可用：项目` 且退出码 1，属正常，照第 3 步登记即可。
- 库里还没有 `data/state.json` 时（0.7.5 起）`check` 给 `no_store` 并通过；要它红就 `fail-on: strict`。
- 非终端（管道、脚本）只输出 JSON，里面有 `ok`、`usable` 和 `integration.rows`：`ok` 说的是库自身读得通，`usable` 才是「这套装通没通」，看后者决定脚本要不要继续。`check` 没有 `--json` 参数——管道里默认就是 JSON。
- 要把四行表存成文件：`intent check --text > 报告.txt`。

## 学习模板.json（照这份存成文件，就叫这个名）

```json
{
  "kind": "project-decision",
  "scope": "project",
  "project_id": "my-repo",
  "status": "active",
  "statement": "订单列表默认每页 50 条",
  "reason": "运营按 50 条核对过导出模板",
  "conditions": ["列表页与导出一次性全量共用同一分页"],
  "exclusions": ["导出一次性全量"],
  "source": {
    "type": "explicit_user",
    "reference": "2026-12-25 的对话",
    "quote": "以后订单列表就按 50 条"
  }
}
```

两处必须改：`project_id` 换成你自己第 3 步的 id；`source.quote` 换成对方真说过的话（`statement` 也是他那句话里定下来的那条）。`conditions` / `exclusions` 决定它什么时候生效、什么时候不生效；`kind` 用 `project-decision` 或 `preference` 都行，前者要求 `scope=project`。
