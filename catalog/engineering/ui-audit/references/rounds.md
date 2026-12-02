# 轮次、修法决定与收敛

一次评审或复核结束后，用 `next` 从运行结果生成下一轮问题清单：

```sh
"$audit" next "$run" -out round2.json [-decisions decisions.json]
```

清单包含复核结论为“仍存在”或“无法验证”的原条目（保留原 ID、原修法，并在 `previous` 中记下这次的结论），以及评审、补查或复核中的新发现。新发现的建议修法为 `unknown` 时，`decision` 留空。补查发现按 profile 中各组的 `owns` 归组，包括本次运行未选的组。命令输出各类数量、未定修法的 ID 和未归组的 ID；`prepare fix` 会拒绝缺少修法或组别的清单。

## 决定修法

评审者给的是局部修法。进入修复前，由用户或主会话写一份决定文件：

```json
{
  "decide": {"review.shell-3": "全站用同一种成对选择器：…",
             "coverage-2": {"decision": "…", "severity": "misleads", "group": "compare"}},
  "drop": ["review.runs-7"],
  "add": [{"id": "hand-1", "group": "compare", "severity": "polish", "problem": "…", "decision": "…"}]
}
```

同一成因出现在多页时，选定一种模式，写明它替换哪些旧模式，避免各修复者各自发明。超出 profile 写入范围或需要产品数据的问题放入 `drop`，并向用户说明。决定文件引用清单中不存在的 ID 时命令报错。

## 何时停止

复核者只在有同条件改前证据时把新发现标为 `introduced`，证据不足时标 `unknown`。改前已存在的打磨问题不报，否则每轮都会新增大量旧问题，清单无法收敛。

每轮之后比较 `next` 的输出：若阻断任务和误导类问题已清零，剩余问题主要是少量 `introduced`，主会话直接修复并复核这几条，然后停止。向用户交付剩余问题、未覆盖的状态，以及本次运行中提交过的表单和写入的数据。
