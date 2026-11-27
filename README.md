# Agent Trace Viz

Agent Trace Viz 将长上下文 Agent 会话转化为可交互的多级语义画布，同时完整保留原始 Trace 供下钻排查。仓库根目录提供可直接给 Agent 使用的 [SKILL.md](SKILL.md)。

## 启动服务（23333 端口）

```bash
python3 server.py --port 23333
```

默认使用**按需加载模式**：页面只先取 Trace 列表（inventory），点击某条 Trace 时才加载它的语义层级（meta + hierarchy）；原始 Span 随后在后台加载；工具调用单独一个包，只有打开 `T Tool` 时才请求。内置示例也走同一套 API，不会预先塞进页面。

- `--snapshot`：可选的离线快照模式，把当时全部 Trace 内嵌进 `report.html`（gzip + ETag + 按 trace 拆 payload），适合断网查看。
- `--refresh-interval 0`：仅快照模式，关闭后台扫描。
- `POST /api/refresh`：仅快照模式，立即重建。
- `GET /api/trace?id=...&layer=semantic|raw|tools|full`：分层取数；`full` 用于兼容完整 AgentTraceDocument。
- `GET /api/snapshot`：仅快照模式返回快照信息。

浏览器支持远程访问 `0.0.0.0:23333`。左侧每条 Trace 显示 Agent、原始 Model、Analyzer；标题栏右上角单独显示 Analyzer。

## Trace 存储规范（`.trace/`）

- 以 `TRACE_` 开头的目录代表一个独立 Trace 包，内部保留 `raw/`、`normalized/`、`aggregated/` 与 `manifest.json`。
- 其他一级目录作为左侧边栏的可折叠分组文件夹；根目录下的 `TRACE_*` 直接平铺展示。
- `manifest.json` 可同时记录原始模型 `model` 与语义聚类模型 `analyzer`（如 `{"harness":"agy","model":"gemini-4-neon","label":"Gemini 4 Neon (Low)"}`）；前端会把两者分开显示。
- `.trace/` 已加入 `.gitignore`，保证仓库零数据依赖。

```bash
# 导入原始归档包到 .trace/TRACE_*
python3 scripts/import_trace_bundle.py /path/to/traces.zip
```

## 语义质量门禁

`aggregated/` 只接受人工语义层。自动生成的「空骨架」只保留层级/时间/span 引用，不写标题、摘要和结论；写入最终 JSON 前运行：

```bash
python3 scripts/check_semantic_quality.py .trace/TRACE_demo/aggregated/trace.json
```

检查器会拒绝空骨架、分类词标题、`包含 N 个子项` 式结论和子标题拼接摘要；构建时也可加 `--strict`。前端不展示质量标签，交付前请以 checker 退出码为准。详见 [`SKILL.md`](SKILL.md) 第 1–2 节。

## 静态 HTML 导出

`build_report.py` 仍可按任意 manifest 生成一次性自包含 HTML（适合分享或归档）：

```bash
python3 scripts/build_report.py --config examples/manifest.json --out-html examples/report.html
```

运行中的服务默认生成的 `report.html` 位于仓库根目录（已 gitignore），它等价于一份持续自动更新的全量离线快照，无需手动导出。

开发文档与验证截图归档于 [`dev/`](dev/)，Agent 使用指引见根目录 [`SKILL.md`](SKILL.md)。
