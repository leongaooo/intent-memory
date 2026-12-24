# Windows 11 · pip (全新 venv) · 2026-12-24

- 版本：`intent-memory 0.7.2`
- 系统：Windows 11 家庭中文版 10.0.26300（x86_64，i7-13700F）
- Python：3.13.3（新建 venv，未复用系统 site-packages）
- 安装：`python -m venv .\venv` + `.\venv\Scripts\pip install intent-memory==0.7.2`
- 宿主：未接（纯 CLI 验收）
- 耗时：约 3 分钟

## intent check 原样输出

```
库   通过    214 条，revision 281
项目  通过    intent-memory → G:\GitHub\intent-memory
钩子  通过    能输出 10 行判断
技能  通过    C:\Users\xc_sc\.agents\skills\personal-intent，0.7.0（本机 0.7.2），版本落后；下一步：intent install-skill
结论  可用：库、项目、钩子都通了
```

跑完 `intent install-skill` 之后，第四行变成：

```
技能  通过    C:\Users\xc_sc\.agents\skills\personal-intent，0.7.2（本机 0.7.2）
```

## 接宿主时的表现（没接就删掉这一节）

未接宿主。这台机器上的钩子来自仓库本身（`intent hook --cwd .`），不是 pip 装的那份。

## 结论

可用。四行里唯一一次失败是第四行：技能目录停在 0.7.0，被 check 指出来了，照它给的命令修好。

## 卡住的地方

无。补一处观察：全新 venv 装出来的 `intent` 读的仍是同一个 `~/.intent-memory` 库，
所以“干净环境”只对代码干净，对数据不干净——这正是预期行为，但第一次装的人容易以为会得到空库。
