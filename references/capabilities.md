# 长期能力资产

沉淀的是已实现并验证、解决一类问题的可复用依据：模块、可预见坑、标准流程。个人取舍继续进入 state/inbox，工程和业务权威资料保留原位置；这里保存入口、用途、适用条件和验证结果，不复制另一套规范，也不把局部修复扩张成通用框架。

## 收集与使用

1. 当前选择需要历史资产时先 brief；在总字符软预算内附带同范围相关 active 资产。未找到可换业务词查询 assets；资产不相关时不强行采用。
2. 遇到已实现且验证过的模块、工具、流程，或代表性根因与恢复经验，核对现有权威资料，按模板 asset-save。AI推测留 candidate；active 必须有可复核证据，执行者核查真实性和范围。工程证据不等于个人偏好。项目经验先留项目范围；跨项目推广需另立有独立依据的global条目，不能直接改原资产范围。
3. 使用前 asset-show 核对完整条件、例外、权威路径和当前版本。module 说明接口与复用点，pitfall 说明触发、前检与恢复，workflow 说明步骤与验收。缺少来源、不适用或依赖已变时停止采用，更新候选或退出状态。
4. 按现有任务证据记录 asset-use：找回与实际采用分开，unknown 不虚构，verified/corrected 带证据。相同使用 ID 可重试，内容变化须新建使用 ID 并沿用任务来源，不覆盖旧结果、不把同任务更新算作独立样本。候选可以检索评审，不能记录为正式采用。

本任务选定唯一资料负责人，默认由主执行者轻量处理；是否委派按独立工作量与并行收益决定，不因任务小而禁止，也不强制创建。仅对值得复用且已验证的新结果按需记录，不强制每次使用都新增事件。不要自动扫描所有历史、每轮全库总结，或为凑三类资产制造内容。资产支持当前已授权任务中的自主复用，不授予修改其他项目、脚本、宿主或外发的权限。

## 命令

在技能目录运行，其他目录使用脚本绝对路径：

```powershell
python -X utf8 scripts/intent.py assets --project PROJECT --query "接口 复用 校验" --budget 3000
python -X utf8 scripts/intent.py asset-show --project PROJECT --id ASSET_ID
python -X utf8 scripts/intent.py asset-save --input asset.json --expected-revision 0
python -X utf8 scripts/intent.py asset-use --input usage.json --expected-revision 1
```

asset-save/asset-use 的 expected-revision 是 assets 返回的独立资产版本，不能使用个人判断 revision。不是并发写的时候可以不带 `--expected-revision`，工具自己取当前值；真撞上冲突时它会把库里的数和这次带的数一并说出来，重读后再存。保存沿用 data/authorization.json、同一写锁和原子替换；冲突重读后判断，禁止盲重试或覆盖文件。相同输入不增加历史；更新保留快照。缺少资产库按空库读取，schema 不支持或资料损坏则明确失败。

模板见 templates/capability.json 和 templates/capability-use.json。source 需保留真实来源与最小原话；authoritative_ref 指向当前权威实现或资料，evidence 为可复核引用。默认只选 active；--include-candidates 仅供评审。空查询用于按范围盘点，limit/budget 仍限制输出，不保证语义召回。

## 三类最小填写入口

按类型复制 `templates/capability-module.json`、`capability-pitfall.json` 或 `capability-workflow.json`；原 `capability.json` 保留兼容，不迁移既有记录。三份都是合成 candidate，不能直接作为真实经验采用。替换 id、已登记 project_id、来源原话、权威路径、条件、例外与业务关键词后，用上面的 asset-save 命令保存；global 必须移除 project_id，不能直接扩大已有资产范围。

| kind | details 必填字段及类型 |
|---|---|
| module | reuse_points：非空字符串数组；interface：非空字符串，写明输入输出和调用方责任 |
| pitfall | triggers、prechecks：非空字符串数组；recovery：非空字符串 |
| workflow | steps、acceptance：非空字符串数组 |

所有类型都必须有非空 conditions、exclusions、keywords 数组，source.reference/source.quote、statement、authoritative_ref；evidence 必须是数组。candidate 可暂缺证据；提升 active 前必须核对真实实现与可复核验证并填写 evidence，CLI 只检查引用结构、不验证真假。不要为过校验填虚构报告。`details.trigger` / `precheck` 文本不能代替 `triggers` / `prechecks` 数组；已有 b1 误用应修正输入，不能放宽契约。额外字段不保证被拒绝；缺少必填字段和类型错误才按当前契约拒绝。

检索只匹配 statement、keywords、conditions 中的英文词与中文二字片段；路径和 details 不参与匹配。有依据的业务叫法与代码符号放 keywords，权威完整路径留 authoritative_ref。词命中不代表语义适用；先查看 matched_count、deferred_count、needs_expansion，预算不足时提高预算或缩小查询，再展开核验。

## 经验退出与重新核验

采用前逐项核对当前调用入口、接口签名与字段、依赖版本，以及完整 conditions/exclusions。入口不再调用旧模块、接口或依赖改变、验证证据不能覆盖当前实现时，立即停止照搬。尚待核实则改 candidate；已确认失效则改 retired，在条件/证据中注明变化依据；不能只因年代久就删除。可修复且已验证的同一身份资产可更新 active；不同接口责任需要独立资产，不能通过改 scope/kind/project_id 冒充原身份。

先 asset-show 与 assets 读取当前独立 revision，再以同 ID 的完整输入执行 asset-save。遇 revision 冲突重读并复核差异，不覆盖并发资料、不移除活动锁。更新会保留旧快照于 capabilities.json 的 history；asset-show 展示当前版本，不是历史浏览命令。默认 assets/brief 排除 candidate 与 retired，--include-candidates 也不包含 retired；历史只读核查原库 history。退役后不能新增正式采用记录，已有 uses 保留。退出后另以新的查询和实际调用检查确认旧入口未被继续采用；仅保存 retired 回执不等于新任务已正确处理。

## 如何评估成果

分别观察资产保存完整性、正确提取与采用、真实任务效果。使用记录允许关联工程结果，但不能自动证明减少返工、用户认可、跨项目有效或长期复利；这些需连续可比任务与成本证据。退役、纠正和失败不能在汇总时省略。check 核验结构和引用边界，不验证外部证据真假或实现仍存在。
