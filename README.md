# Agent Trace Viz

Agent Trace Viz 将长上下文 Agent 会话转化为可交互的多级语义画布，同时完整保留原始 Trace 供下钻排查。仓库根目录提供可直接给 Agent 使用的 [SKILL.md](SKILL.md)。

## 启动服务（23333 端口）

```bash
python3 server.py --port 23333
```

默认使用**离线快照模式**：服务启动时把 `.trace/` 中当前全部 Trace（含内置示例）内嵌进自包含的 `report.html`，浏览器访问 `http://localhost:23333` 后即使断网或关闭服务也能继续点击浏览。后台默认每 2 秒扫描一次 `.trace/`，Agent 完成新 Trace 分析并写入 `aggregated/` 后会自动重建快照；已打开的页面会提示「重新载入」。快照响应默认 gzip 压缩（约 7.6MB → 1.6MB）并带 ETag，重复打开走 304；前端按 trace 拆成独立 payload，首屏只解析 inventory，点击某条 Trace 时才解析对应数据块。

- `--live`：退回旧的实时 API 模式（每次点击向后端取数据）。
- `--refresh-interval 0`：关闭后台扫描，仅在页面请求或手动刷新时重建。
- `POST /api/refresh`：立即重建快照（Agent 分析完成后可主动调用）。
- `GET /api/snapshot`：查看当前快照的 Trace 数量与生成时间。

浏览器支持远程访问 `0.0.0.0:23333`。服务仍暴露 `GET /api/traces` 与 `GET /api/trace?id=...` 供调试和 Agent 使用。

## Trace 存储规范（`.trace/`）

- 以 `TRACE_` 开头的目录代表一个独立 Trace 包，内部保留 `raw/`、`normalized/`、`aggregated/` 与 `manifest.json`。
- 其他一级目录作为左侧边栏的可折叠分组文件夹；根目录下的 `TRACE_*` 直接平铺展示。
- `.trace/` 已加入 `.gitignore`，保证仓库零数据依赖。

```bash
# 导入原始归档包到 .trace/TRACE_*
python3 scripts/import_trace_bundle.py /path/to/traces.zip
```

## 语义质量门禁

`aggregated/` 只接受人工语义层，自动基线（`阶段1·查看与定位` 之类）只能作为预览。写入最终 JSON 前运行：

```bash
python3 scripts/check_semantic_quality.py .trace/TRACE_demo/aggregated/trace.json
```

检查器会拒绝基线、分类词标题、`包含 N 个子项` 式结论和子标题拼接摘要；构建时也可加 `--strict`。前端不展示质量标签，交付前请以 checker 退出码为准。详见 [`SKILL.md`](SKILL.md) 第 0 节。

## 静态 HTML 导出

`build_report.py` 仍可按任意 manifest 生成一次性自包含 HTML（适合分享或归档）：

```bash
python3 scripts/build_report.py --config examples/manifest.json --out-html examples/report.html
```

运行中的服务默认生成的 `report.html` 位于仓库根目录（已 gitignore），它等价于一份持续自动更新的全量离线快照，无需手动导出。

开发文档与验证截图归档于 [`dev/`](dev/)，Agent 使用指引见根目录 [`SKILL.md`](SKILL.md)。
