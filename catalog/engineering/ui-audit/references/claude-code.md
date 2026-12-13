# 用 Claude Code Workflow 调度 UI 审计

Claude Code 通过 engineering 插件发现本技能。主会话确定范围，按[运行步骤](run.md)准备运行，再用 Workflow 工具在后台按顺序派出角色。Workflow 会一次派出十几位代理、运行数小时，只在用户明确要求多代理编排或调用本技能时使用。启动前告诉用户步骤数和预计时长，并提示可用 `-groups` 只审部分组。

## 启动

1. 运行 `prepare`，长期留存时用 `-out` 指向项目里已被 Git 忽略的新目录。
2. 读取 `<run>/plan.json`。
3. 读取 `<skill_dir>/scripts/claude-workflow.js`，把全文作为 Workflow 的 `script` 传入：Workflow 只按路径加载工作目录内的脚本，插件目录不在其中。续跑时使用 Workflow 返回的脚本路径。`args` 为 `{"audit": "<skill_dir>/scripts/ui-audit", "run": "<run>", "plan": <plan.json 的内容>}`。

脚本不读文件也不运行命令。每一步派一位新代理：它自己运行 `packet` 取得任务，按 `prompt` 操作，把结果写到 `resultPath`。独立复核者先写首包观察，再在同一上下文按[交接步骤](run.md)取包核对原问题。写完最终结果后运行 `check`，直到通过或记录失败原因。程序校验仍由 `check` 完成，代理只回报该步是否通过。

脚本的顺序与 Codex 相同：评审并行，全部结束后补查；修复每次一位写入者；任一修复步骤未通过校验或没有返回，后续写入全部停止；写入停止后按组并行复核。

## 结束与恢复

Workflow 返回后，主会话运行 `status` 和 `finish`，读取 `report.json`。代理的回报只是线索，结论以 `check` 和 `finish` 为准。

某步因网络等原因失败时，先用 `status` 查看各步状态。Workflow 的续跑会重跑第一个失败调用之后的全部调用；已通过 `check` 的步骤再取任务包会被拒绝，代理据此回报即可。写入步骤失败后不要续跑剩余修复：用 `next` 生成清单，在新一轮里处理。
