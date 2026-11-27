# Agent Trace Viz

Agent Trace Viz 将长上下文 Agent 会话转化为可交互的多级语义画布，同时完整保留原始 Trace 供下钻排查。仓库根目录提供可直接给 Agent 使用的 [SKILL.md](SKILL.md)。

## 启动服务（23333 端口）

```bash
python3 server.py --port 23333
```

浏览器访问 `http://localhost:23333`（支持远程访问 `0.0.0.0:23333`）。服务会自动扫描 `.trace/` 目录并暴露 `GET /api/traces` 与 `GET /api/trace?id=...`。

## Trace 存储规范（`.trace/`）

- 以 `TRACE_` 开头的目录代表一个独立 Trace 包，内部保留 `raw/`、`normalized/`、`aggregated/` 与 `manifest.json`。
- 其他一级目录作为左侧边栏的可折叠分组文件夹；根目录下的 `TRACE_*` 直接平铺展示。
- `.trace/` 已加入 `.gitignore`，保证仓库零数据依赖。

```bash
# 导入原始归档包到 .trace/TRACE_*
python3 scripts/import_trace_bundle.py /path/to/traces.zip
```

## 静态 HTML 导出

```bash
python3 scripts/build_report.py --config examples/manifest.json --out-html examples/report.html
```

开发文档与验证截图归档于 [`dev/`](dev/)，Agent 使用指引见根目录 [`SKILL.md`](SKILL.md)。
