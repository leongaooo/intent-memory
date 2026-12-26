## 这份 PR 是什么

- [ ] 一条判断 / 一套职业场景（`evals/bench/roles/`、体验页岗位卡）
- [ ] 一份漏判报告（`testing/break-cases/`）
- [ ] 一次门禁实跑（`testing/gate-reports/`）
- [ ] 文档 / 代码

## 先跑这三条里的对应一条，把输出贴下面

不用全跑，挑你这个 PR 对应的：

```bash
# 判断 / 岗位场景：自检这套的三个命中、三个该放行
python -X utf8 evals/new_preset.py --check <你的 key>

# 漏判报告 / 门禁实跑：确认文件格式能被认
python -X utf8 -m unittest evals.test_gate_misses evals.test_gate_reports

# 代码 / 文档：整套测试
python -X utf8 -m unittest discover -s evals -p "test_*.py" -q
```

```
把输出贴在这里（最后几行就够）
```

## 脱敏

- [ ] 没有公司内部资料、客户名单、报价、账号信息
- [ ] 业务话术按需改写过，但漏判报告里的原话保持原样（润色过的句子会把漏判藏回去）

## 两件我会做的事

合并时提交里带 `Co-authored-by`，署名进 README / WEEKLY。
合不进去的会说清为什么不，不晾着——48 小时内回。
