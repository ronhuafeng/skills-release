# 准备、校验与汇总一次运行

两种客户端共用本地命令 `scripts/ui-audit`。它通过 `uv` 运行 Python 脚本，准备任务包、检查报告、汇总证据并生成下一轮清单。首次使用需安装 `uv`。它会准备 Python 3.11 或更高版本，并按 [requirements.txt](../scripts/requirements.txt) 安装依赖。下文的 `skill_dir` 是含本技能 `SKILL.md` 的绝对路径。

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
    "sources": ["src/routes/checkout.ts"],
    "owns": ["/checkout", "src/routes/checkout"]
  }]
}
```

每组给出入口、可在结果页辨认的状态、允许的操作和次数。共享组件组排在依赖它的组之前。修复用 `writePaths` 指定可改的项目目录，`gates` 列出真实门禁命令。`owns` 可选，列出路径或源码片段，用于把补查发现归到本组。使用带 `network` 或 `readPaths` 的旧 profile 时，工具和站点的实际访问范围由当前会话决定。

项目没有可用的浏览器工具时，`browser` 可指向本技能的截图脚本，并在 `capture` 中配置它：

```json
"browser": "用 node <skill_dir>/scripts/shoot.mjs <path> --profile <profile> --out <证据目录>/<名称> 打开页面。它按 widths 保存原尺寸分段截图，输出测量和表单默认值。--submit N 按默认值提交第 N 个表单，--click 点击一个元素，--offset 截取长页下段。用 Read 读取截图。",
"capture": {
  "base": "http://localhost:3000",
  "login": {"path": "/login", "user": "preview", "userField": "#username",
            "passwordField": "#password", "secretFile": ".local/preview-password.txt"},
  "submitAllow": "/compare$",
  "selectors": {"main": "main", "tableWrap": ".table-wrap", "answer": ".answers", "nav": "nav a"},
  "peers": {"orderActions": ".orders > li > button"}
}
```

脚本只读 `secretFile` 中的本地测试口令，不输出它。非 GET 表单只在提交地址匹配 `submitAllow` 时提交。服务不热加载代码时，在 `rules` 写明代理如何在自己的端口启动预览实例。

默认选择 `review`。对于 `fix` 和 `verify`，问题清单是 JSON 数组，每条含唯一的 `id`、已配置的 `group` 和 `problem`。修复还需要选定的 `decision` 与 `severity`，后者为 `blocks-task`、`misleads`、`costs-effort` 或 `polish`。保留原条目的复现条件和额外宽度。若用户要求评审后修复，先按[轮次说明](rounds.md)形成清单，再进入修复。只要求评审时交付发现和缺口。

## 运行步骤

1. 从项目根目录准备一次运行。`prepare` 输出运行目录的绝对路径，其中的 `plan.json` 列出步骤键。默认输出到系统临时目录，长期留存时用 `-out PATH` 指定一个新目录。用 `-groups a,b` 可只选部分组。只查看计划时可用 `"$audit" review -profile "$profile" -plan`。

   ```sh
   audit="$skill_dir/scripts/ui-audit"
   run=$("$audit" prepare review -profile "$profile")
   # 或者选择修复、单独复核
   # run=$("$audit" prepare fix -profile "$profile" -problems "$problems")
   # run=$("$audit" prepare verify -profile "$profile" -problems "$problems")
   ```

2. 每一步由一位新角色执行：运行 `"$audit" packet "$run" "$key"` 取得该步的 `prompt`、`schema` 和 `resultPath`，按 `prompt` 操作，把原始 JSON 写到 `resultPath`，证据存入指定目录。复核尤其要用新上下文，修复者的报告留在主会话。各客户端如何分派见 [Codex](codex.md) 和 [Claude Code](claude-code.md)。
   复核由同一位新角色分两次取包。首包只给任务条件和所需宽度，按首包要求写入独立观察或具体缺口。再次运行同一条 `packet` 命令取得原问题和最终结果格式。主会话只在最终结果写好后运行 `check`。将 profile 中的任务描述保持中性，不写入原结论。分步交接用于减少判断偏差，不提供文件访问隔离。
3. 运行 `"$audit" check "$run" "$key"`。若仅缺字段或已有证据的路径写错，让原角色补正后重新校验，避免重放页面写入。若角色无法补正或退出且没有结果，用 `"$audit" check "$run" "$key" "实际失败原因"` 记录。明确回报的门禁失败会停止后续写入。写入停止后，按当前版本复核完整原清单。`"$audit" status "$run"` 列出每步的状态，不改变运行。
4. 运行 `"$audit" finish "$run"`，按 `report.json` 交付原 ID 结论、新发现、证据和未覆盖范围。`incomplete` 返回非零。`complete` 表示所需步骤有结果，仍可能发现新问题或有原问题尚存。程序检查 ID、要求宽度、非空证据文件、补查结论、新发现的来源和门禁回报。页面可用性和修改效果以实际操作与独立观察为准。

**中断后恢复。** 先用 `status` 核对各步，再核对仍在运行的角色和结果文件。角色仍在运行时继续等待，结果已写入时直接 `check`。若会话丢失且修改或限次提交可能已经生效，先从页面或工作区读回结果。仍无法确认时，记录失败原因，再按当前版本独立复核。重复取得任务包本身不能证明该步尚未执行。
