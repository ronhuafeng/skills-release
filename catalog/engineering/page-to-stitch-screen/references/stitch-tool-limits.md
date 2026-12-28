# Stitch 工具限制

这些限制来自两次页面画面制作：2026-11-20 的一次经 MCP 工具完成，2026-12 的一次由脚本直接调用接口，上传了 33 页。它们是当时的观察，不是 Stitch 的承诺。工具签名变化时，以当前工具为准。

## 直接调用接口

- 接口地址是 `https://stitch.googleapis.com`，用请求头 `X-Goog-Api-Key` 认证。
- `POST /v1/projects/{project}/screens:batchCreate` 可以一步新建带 HTML 的画面。`createScreenInstances` 为 `true` 时同时建立画布实例。
- 其余操作用 `POST /mcp` 调用同名 MCP 工具，参数相同。
- 脚本调用 `download_file` 取回了约 61 KB 的全文，没有截断。这是当时最大的一页，更大的文件没有试过。

## 上传与主题

- `upload_design_md` 只接收 `projectId` 和 `designMdBase64`。它不接收本地文件路径。
- 工具参数里的 `$(...)` 不会展开。Base64 必须是已经算好的字符串。
- 创建设计系统后，主题主色可能与 token 文件不同。画面合同仍使用来源色值，不改 token 文件。
- 生成器可能留下 `text-primary`、`bg-primary`、`text-info`、`border-info`、`bg-accent`。精确画面改用本地 HTML 中的字面色值。

## 画面

- `generate_screen_from_text` 只负责建立一张桌面画面。精确修改用 `update_screen`：`updateMask` 为 `html_code`，HTML 放在 `htmlCodeBase64`。
- `edit_screens` 可以返回成功，但 HTML 文件 ID 不变。文件 ID 不变就是没有改到画面。
- `list_screens` 可能漏掉新画面。screen ID 以生成结果和 `get_project` 为准。
- 经模型读取很长的 Base64 可能被截断。按约 1200 字符分段读取，再原样拼接。

## 读取与验收

- 下载地址直接请求会返回 401。用 `download_file`。
- 经模型读取 `download_file` 的工具输出时，大约 20 KB 以上的 HTML 会被截断。截断结果不能做哈希。脚本直接调用时没有出现截断。
- `update_screen` 返回的 contribution 地址可以取回全文。用这篇全文做 sha256。
- `get_screen` 返回的宽高是截图尺寸，不是画布实例尺寸。
- 缩略图分辨率不足以判断颜色、字号和圆角。

## 画布

- 修改画布前先 `get_project`。
- `update_project` 的 `updateMask` 使用 `screen_instances` 时，提交的是完整实例表。漏掉旧实例会从画布移除它们。
- 失败的重复画面改为隐藏。不要为了清理而整表替换成部分列表。
- 并行 Stitch 调用可能返回 `runtime_capacity_exceeded`。写操作一次只发一个。

## 浏览器导出

- 原生视频播放器导不出来。
- 吸底操作条在整页截图里可能压住正文。先看首屏截图，再判断是不是布局错误。
- 无头浏览器里的空日期框可能显示英文格式。
- iframe、shadow DOM 和内部滚动位置不会导出。模态弹窗和 popover 需要用 `--css` 定位。脚本会在 `warnings` 里列出这些内容。
- Google Fonts 保留为外部链接，其余字体写进文件。中文字体内嵌后，文件可能明显变大。
