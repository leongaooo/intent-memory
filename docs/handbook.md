# intent-memory

自包含、可迁移的个人意图、工程经验与能力资产技能。中小型任务优先快速修复，实质任务默认检索并复用相关成果，按价值最小识别和沉淀新决策、经验与能力；复杂任务按并行收益加深。不依赖常驻服务、模型 API 或数据库。

## 接入

全局入口指向实际安装路径的 SKILL.md：实质任务开始做一次聚焦检索，复用相关判断、模块、工具和踩坑经验；纯机械编辑和单纯事实查询保持轻量。已有判断无变化则复用；普通缺陷和临时状态不强制保存个人事件，但代表性、可复用经验按工程或能力资产入口保留。学习代理可按独立工作量与并行收益选择，不因任务小而禁止，也不强制创建。当前要求立即用于实施，必要验证完成即交付；值得保留而未保存的项说明具体原因，不承诺后台补写。

首次写入按 learning-policy.md 核验真实授权，保持单写者和 CLI 锁/revision。复杂委派才读 learning-agent.md，接管前确认原写者停止并重读资料。仅写本技能授权 data，不扩大权限或写平台个人记忆。宿主入口同步不证明旧会话热更新。

## 与 UI 质量能力配合

实质界面任务按 `references/ui-collaboration.md` 与宿主 UI 契约联合检索、分类记录和分别核验。两套资料与授权保持独立，同一任务证据通过引用关联。本技能可独立迁移；缺少宿主 UI 能力时继续已有工程流程并说明证据缺口，无须复制整套 UI 规范。

## 开始使用

在技能目录执行 `python -X utf8 scripts/intent.py init`。此操作只在资料缺失时建立空文件，不覆盖已有资料。公共包默认关闭学习；用户明确授权后，按 `templates/authorization.json` 建立本机的 `data/authorization.json`，记录真实授权来源。`learn` / `record` / `apply` / `project` 均要求授权。

```powershell
python -X utf8 scripts/intent.py project --id demo-product --name "示例产品" --intent "目标与边界" --expected-revision 0
python -X utf8 scripts/intent.py brief --project demo-product --query "目标取舍"
```

项目 ID 应稳定，不绑定绝对路径。多仓库产品共用 ID；workspaces 字段可通过 project 的 `--workspace` 更新本机映射，迁移后重新绑定。项目被检索到不等于当前业务事实已经验证。

## 数据与学习

- `data/state.json`：带 revision 的权威状态，含项目与判断；所有改动用 CLI 串行提交。
- `data/index.md`：CLI 生成的摘要，可由 `index` 重建，不手工编辑。
- `data/inbox/*.json`：不可覆盖的原始事件，也承担最小案例档案；state 的 applied_events 区分已整理事件。
- `data/authorization.json`：当前用户对本资料库的持续学习授权。
- `evals/runs/`：本地执行证据与备份，公共包和私人迁移包均不自动包含。

资料没有自动提交、定时任务或云同步。多个会话可 record；learn/apply/project 串行，遇到锁或 revision 冲突重新读状态后评估，不盲重试。崩溃遗留锁需确认无写进程再人工移除。

## 更新与迁移

当前技能版本以 version.json 为准，数据格式为 1。升级前导出私人包；只替换程序与规则，保留 data。程序不支持的数据版本会拒绝操作，不能以 init 重置修复。第一版不提供跨版本自动迁移。

公共包不带本用户资料；私人包只在用户指定用途下传递。不要直接把整个已学习目录推送公开仓库。`export` 不联网、不上传，已有输出文件拒绝覆盖。

## 检查

```powershell
python -X utf8 scripts/intent.py check
python -X utf8 -m unittest discover -s evals -p "test_*.py" -v
```

`check` 会按应用顺序重放 `data/inbox` 里的事件，和 `data/state.json` 的规则逐条逐字段比对。不一致时它列出规则 id、字段名和两边各自的值（只在一边存在的规则也会点出来），只读不写。确认历史才是准的时候加 `--repair`：先把原状态备份到 `data/backups/state-<时间>.json`，再按重放结果改回来，并在输出里说明改了几处、去掉几条、补回几条。

公开行为场景参见 `evals/evals.json`。本机如有 `evals/validation.md`，其中记录实际执行与限制；公共包不携带私人运行证据。对其他平台的支持以实际接入验证为准。

## 纠正记录与核验

有持久复用价值的新用户决策查重后按授权最小保存；已实现且验证过的模块、工具和流程，以及代表性根因与恢复步骤，分别按 `references/capabilities.md` 和工程权威位置保存入口、条件与证据。当前要求立即用于实施，不要求先派发或先落盘。用 `learn --input feedback.json --expected-revision REVISION` 写入判断，用 `asset-save`/`asset-use` 管理能力资产；相同内容可重试恢复。仅核验实际新增或修改记录，可用 `review --reference TASK --event ID` 检查指定事件。无需新增时不强制回执或 review；普通缺陷和临时状态不要求个人事件。保存受阻说明具体项，不延迟已完成任务或承诺后台补写。

## 按需摘要与效率闭环（0.4.0）

优先 brief，按已登记workspace或明确项目识别范围；独立读取global，按词匹配选择项目判断，预算不足显式标记，不截断条件/例外。show按ID展开来源，assess按最小反馈给同范围查重线索，outcome记录实际应用结果；方法、预算及边界见 references/efficiency.md，结果输入见 templates/outcome.json。旧search/learn/review和数据格式1保持兼容。

程序从已提交结果生成收集重点，在词匹配同分时有限调整关注顺序。原始事件保留；主执行者仍负责语义、实际验证及review。不自动修改偏好权威、技能代码或宿主规则，不承诺所有工作区已自动接入。新的项目简介只放长期背景，当前任务阶段按当前指令；不批量重写旧项目。

## 长期能力资产（0.5.0）

三类资产 `module / pitfall / workflow` 在 data/capabilities.json 独立维护，旧资料无需迁移。任务 brief 可按预算提取，`assets` 专门检索，`asset-show` 展开；`asset-save` 与 `asset-use` 沿用资料授权和写锁，使用独立资产 revision。操作格式、范围与证据要求见 [能力资产](references/capabilities.md)。没有后台自动采集或代码自我更新。

可填写合成入口为 `templates/capability-module.json`、`capability-pitfall.json`、`capability-workflow.json`。默认 candidate，active 必须另填真实证据；pitfall 的 triggers/prechecks 必须是数组。采用前核对当前入口、接口和依赖；不适用时停止并按 candidate/retired 更新，保留 revision/history，详见能力资产参考的退出条件。

## 隔离场景实验室（0.6.0）

主动在合成环境验证多轮学习与纠正、项目隔离、预算、三类资产及故障恢复，并用错误负对照检查判定器。入口和有限迭代方法见 [模拟评测](references/simulation.md)。无需等待新真实任务；模拟用户反馈不进入真实学习库。

0.6.1 增加独立场景作者与执行者分离的连续学习入口 `evals/independent_lab.py`，逐轮揭示六类任务并封存评分答案，另有新执行者处理预留任务。复跑必须使用新的证据目录，详见模拟评测；框架检索和学习算法不变。

0.6.2 增加 `evals/paired_lab.py`：两个全新执行者分别在空库与合成学习库上处理相同库存任务，提交配置并生成可核验的批次分配产物。原始提交和失败输入分别留档，固定答案分别检查配置与产物；观察到的任务匹配差异不代表长期业务收益或总成本下降。

## 主执行者的有界学习收尾

交付前由主执行者负责一次有界学习收尾：只检查本次新增的用户决定、已验证能力与代表性经验，分别判为已保存、已有等价内容可复用、无需保存或受阻未保存；有价值的新项才按授权最小写入并核验。子代理完成不替代此责任；交接时只带必要来源、条件及证据，不重翻全量历史。仅有新增或受阻时向用户简述学习结果，机械编辑不强制学习记录或回执。
