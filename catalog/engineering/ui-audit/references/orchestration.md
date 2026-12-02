# 用 Codex 原生子代理调度 UI 审计

用户在待审项目的 Codex 对话中调用 `$ui-audit`。主会话确定范围、派工并等待结果。子代理实际操作页面，继承当前会话可用的浏览器工具和项目权限。本地命令 `scripts/ui-audit` 通过 `uv` 运行 Python 脚本，准备任务包、检查报告并汇总证据。首次使用需安装 `uv`。它会准备 Python 3.11 或更高版本，并按 [requirements.txt](../scripts/requirements.txt) 安装依赖。

## 首次使用

让 Codex 能发现本技能，例如将完整技能目录安装到项目的 `.agents/skills/ui-audit/`。在待审项目根目录运行一次角色安装命令。下文的 `skill_dir` 是含本技能 `SKILL.md` 的绝对路径。

```sh
"$skill_dir/scripts/install-agents" --project "$PWD"
```

在已信任该项目的新 Codex 对话中，检查原生派工工具的角色类型能否选到下表中的注册名。技能目录里的 `agents/openai.yaml` 提供界面元数据，四个 TOML 安装在项目的 `.codex/agents/`。若用户选择跨项目安装，可使用 `--user`。遇到同名配置冲突，先比较差异。若当前会话仍无法选择角色，记录缺少哪个角色及受影响的步骤。

## 确定本轮输入

复用项目已有的审计 profile。只有自然语言需求时，主会话根据用户目标、实际入口、项目断点和工具整理一份临时 JSON。写明什么页面结果可以证明任务完成。下面是一组示例。

```json
{
  "browser": "使用项目的浏览器工具打开测试站，保存原尺寸截图和 DOM 记录。",
  "widths": [1440, 900, 375],
  "sources": ["docs/DESIGN.md"],
  "writePaths": ["src"],
  "gates": ["npm run lint", "npm test"],
  "groups": [{
    "key": "checkout",
    "entries": ["/checkout"],
    "states": ["默认表单", "含所选配送方式的报价"],
    "operations": "在合成订单上提交一次报价预览。后续检查重用已生成的报价。",
    "sources": ["src/routes/checkout.ts"]
  }]
}
```

每组给出入口、可在结果页辨认的状态、允许的操作和次数。共享组件组排在依赖它的组之前。修复用 `writePaths` 指定可改的项目目录，`gates` 列出真实门禁命令。使用带 `network` 或 `readPaths` 的旧 profile 时，工具和站点的实际访问范围由当前 Codex 会话决定。

默认选择 `review`。对于 `fix` 和 `verify`，问题清单是 JSON 数组，每条含唯一的 `id`、已配置的 `group` 和 `problem`。修复还需要选定的 `decision` 与 `severity`，后者为 `blocks-task`、`misleads`、`costs-effort` 或 `polish`。保留原条目的复现条件和额外宽度。若用户要求评审后修复，先将已确认的问题和选定修法形成清单，再进入修复。只要求评审时交付发现和缺口。

## 分派与等待

| 原生角色 | 何时分派 | 交接 |
| --- | --- | --- |
| `ui_audit_reviewer` | 每组选一位，可并行 | 入口、允许的操作、状态和宽度。 |
| `ui_audit_coverage` | 所选组的评审均已返回或已记录失败后 | 实际访问、已有证据、缺口和不可用组。对照源码补走。 |
| `ui_audit_fixer` | 按配置组顺序，每个非空批次新开一位 | 先修影响任务的问题，再修打磨项。同一工作区只保留一个写入者。 |
| `ui_audit_verifier` | 写入都已停止后按组并行，也可独立运行 | 原清单、触发条件、待验版本和自己的证据目录。 |

并行数受当前 Codex 会话限制。若各组会切换同一个可变预览会话，为每组隔离预览数据或依次执行。修复与复核的交接规则见[按清单工作](verification.md)。

1. 从项目根目录用下列命令准备一次运行。`prepare` 输出运行目录的绝对路径。读取其中的 `plan.json` 获得步骤键。默认输出到系统临时目录，长期留存时用 `-out PATH` 指定一个新目录。用 `-groups a,b` 可只选部分组。只查看计划时可用 `"$audit" review -profile "$profile" -plan`。

   ```sh
   audit="$skill_dir/scripts/ui-audit"
   run=$("$audit" prepare review -profile "$profile")
   # 或者选择修复、单独复核
   # run=$("$audit" prepare fix -profile "$profile" -problems "$problems")
   # run=$("$audit" prepare verify -profile "$profile" -problems "$problems")
   ```

2. 每次派工前运行 `"$audit" packet "$run" "$key"`。将返回的 `agentType` 用作原生派工工具的角色类型。交给新子会话该步骤的 `prompt`、`schema`、`resultPath`，也可把本步任务包保存为文件并只传它的绝对路径。在支持 `fork_turns` 的客户端指定 `"none"`，其他客户端选择等效的新上下文。尤其在复核时，修复者的报告留在主会话。
3. 等待角色把原始 JSON 写到 `resultPath`，将证据存入指定目录。运行 `"$audit" check "$run" "$key"`。若仅缺字段或已有证据的路径写错，让原角色补正后重新校验，避免重放页面写入。若角色无法补正或退出且没有结果，用 `"$audit" check "$run" "$key" "实际失败原因"` 记录。明确回报的门禁失败会停止后续写入。写入停止后，按当前版本复核完整原清单。
4. 运行 `"$audit" finish "$run"`，按 `report.json` 交付原 ID 结论、新发现、证据和未覆盖范围。`incomplete` 返回非零。`complete` 表示所需步骤有结果，仍可能发现新问题或有原问题尚存。程序检查 ID、要求宽度、非空证据文件、补查结论和门禁回报。页面可用性和修改效果以实际操作与独立观察为准。

**中断后恢复。** 先核对先前派出的子代理和结果文件。子代理仍在运行时继续等待，结果已写入时直接 `check`。若会话丢失且修改或限次提交可能已经生效，先从页面或工作区读回结果。仍无法确认时，记录失败原因，再按当前版本独立复核。重复取得任务包本身不能证明该步尚未执行。
