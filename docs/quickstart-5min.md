# 5 分钟：从空库到「结论 可用」（0.7.4 实测，照抄就能通）

适配 `pipx install intent-memory==0.7.4`（最新版）。0.7.3 与 0.7.2 的步骤、revision 号、四行表都与此完全相同，三版逐条跑过。全程只写你自己的目录，不动仓库。

```bash
# 1. 建库
intent init

# 2. 打开写权限（原话要真，这是后面所有判断的来源）
intent authorize --source chat --quote "我要它记住我定过的取舍"

# 3. 登记当前目录为一个项目（--workspace 写这个目录的绝对路径）
#    --expected-revision 0：authorize 不占 revision，建库后仍是 0（实测）
intent project --id my-repo --name "my-repo" --intent "这个目录要解决什么" \
  --workspace "$(pwd)" --expected-revision 0

# 4. 学第一条判断（登记项目后 revision 是 1）
intent learn --input 学习模板.json --expected-revision 1

# 5. 看结论（要给人看的四行表一定加 --text）
intent check --text
```

走到这里应看到：

```
库   通过    1 条，revision 2
项目  通过    my-repo → /…/你的目录
钩子  通过    能输出 2 行判断
结论  可用：库、项目、钩子都通了
```

技能行 `不适用` 不阻断（只用 MCP 的宿主本来就不装技能）。

## 四个会把人带偏的坑（实测）

1. **`expected-revision` 只能从 `intent check` 里抄**：`init` 是 0、`authorize` 不占号（还是 0）、登记项目变 1、学会一条变 2。随手写大一号就回 `Revision conflict`，什么都不写。
2. **`learn` 的 JSON 少一个字段就报一个错**，按顺序是 `statement` → `reason` → `conditions` → `exclusions` → `source.reference`（另有 `source.quote`）。`exception / reversal / acceptance` 可省。
3. **钩子只贴 `status=active` 且 `source.type=explicit_user` 的判断**。模板默认 `candidate`，不改这两处，`check` 说钩子没输出。
4. **`record --example` 与 `learn --example` 这一版都还没有**（报错要 `--input`）。要模板就照本页下面那份存成 `学习模板.json`。

## 版本与退出码（0.7.4）

- 看版本：`intent --version` → `intent-memory 0.7.4`（0.7.3 起有；0.7.2 及以前只能 `pip show intent-memory`）。
- 第一次 `check` 必然 `结论 不可用：项目` 且退出码 1，属正常，照第 3 步登记即可。
- 非终端（管道、脚本）只输出 JSON，里面有 `ok`、`usable` 和 `integration.rows`：`ok` 说的是库自身读得通，`usable` 才是「这套装通没通」，看后者决定脚本要不要继续。
- 要把四行表存成文件：`intent check --text > 报告.txt`。

## 学习模板.json（照这份存成文件，就叫这个名）

```json
{
  "kind": "preference",
  "scope": "project",
  "project_id": "my-repo",
  "status": "active",
  "statement": "对外发的数字先跑一遍基准，对不上就不发",
  "reason": "发一次带错数字的版本，比晚一天发贵得多",
  "conditions": ["这条数字要对外"],
  "exclusions": ["只是本地看看"],
  "source": {
    "type": "explicit_user",
    "reference": "2026-12-24 对话",
    "quote": "把这里换成对方的原话"
  }
}
```

两处必须改：`project_id` 换成你自己第 3 步的 id；`source.quote` 换成对方真说过的话。`statement` 是你想让 agent 记住的那条判断，`conditions` / `exclusions` 决定它什么时候生效、什么时候不生效。
