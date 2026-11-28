# TraceFold

[English](README.md) | [简体中文](README.zh-CN.md)

**TraceFold** 将冗长、嘈杂的 Agent 执行日志转化为可交互的多级语义画布（`L1 阶段 → L2 任务 → L3 意图 → 原始 Trace`），同时无损保留原始工具调用、原子命令拆解与完整证据链。

> **中文 Trace 使用提示**：仓库根目录同时提供英文版 [`SKILL.md`](SKILL.md) 与中文版 [`SKILL.zh-CN.md`](SKILL.zh-CN.md)。**若待分析的 Trace 为中文，请优先使用 [`SKILL.zh-CN.md`](SKILL.zh-CN.md)**，以便聚类 Agent 直接沿用中文参考表达与展示规范。

> 需要 Python 3.10+（仅标准库）。

**版本：** [0.1.0](CHANGELOG.md)

---

## 快速开始：从 Trace 到语义画布

1. **给 Agent 一个 Trace 路径。** 例如：
   ```text
   /path/to/session.jsonl
   ```
   源文件可以是 Codex / Claude Code 的 JSONL 会话，也可以是通用 JSONL Trace。

2. **让 Agent 按 Skill 做语义分析。** 中文 Trace 指向 [`SKILL.zh-CN.md`](SKILL.zh-CN.md)，英文 Trace 指向 [`SKILL.md`](SKILL.md)。Agent 会先把会话标准化到 `.trace/TRACE_<name>/normalized/`，再把 Span 聚类成 L1/L2/L3、编写 `overlay.json`，并用 `build_report.py --strict` 和 `check_semantic_quality.py` 校验，最后写入 `aggregated/trace.json`。

3. **打开画布。**
   ```bash
   python3 server.py --port 23333
   ```
   浏览器访问 `http://localhost:23333`（默认监听 `0.0.0.0:23333`）。页面先加载 Trace 清单，再按需加载 `semantic`、`raw`、`tools` 三层数据。

![TraceFold 画布：CPElide 论文实验复现 Trace](assets/tracefold-quickstart.png)

### 可选离线快照模式

```bash
python3 server.py --snapshot --port 23333
```

自动生成内嵌全部 Trace 的静态 `report.html`，并在 `.trace/` 变更时自动重建。

---

## 仓库结构

```text
agent_trace_viz/
├── SKILL.md                   # 英文版 Agent Skill
├── SKILL.zh-CN.md             # 中文版 Agent Skill（中文 Trace 推荐使用）
├── server.py                  # 根目录服务启动入口（调用 tracefold/server.py）
├── tracefold/                  # 核心源码与服务实现
│   ├── adapters/              # 多 Harness 标准化适配器（Codex、Claude Code、通用）
│   ├── aggregator/            # 语义合并、结构校验与质量检查
│   └── server.py              # 分层按需加载 HTTP 服务
├── scripts/                   # 供 Agent 调用的 CLI 工具脚本
│   ├── build_report.py        # 标准化 / 合并 Overlay / 导出静态 HTML
│   ├── check_semantic_quality.py
│   └── import_trace_bundle.py # 导入原始归档包到 .trace/TRACE_*
├── schemas/trace_schema.json  # 统一 AgentTraceDocument Schema
├── template/trace_viewer.html # 零构建单文件统一横向画布前端模板
├── examples/                  # 精选示例与 examples/raw/ 原始 Codex 会话
├── assets/                    # README 截图
├── tests/                     # 单元测试与集成测试
└── dev/                       # 开发设计文档、迭代日志与验证截图
```

---

## Trace 存储规范（`.trace/`）

- `.trace/` 已加入 `.gitignore`，保证仓库零数据依赖。
- 以 **`TRACE_`** 开头的文件夹代表一个独立 Trace 包（内部保留 `raw/`、`normalized/`、`aggregated/trace.json` 与 `manifest.json`）。
- 位于 `.trace/` 根目录的 `TRACE_*` 直接平铺展示；其他一级目录作为侧栏可折叠分组。
- 若某个 Trace 包无法解析，前端会直接展示诊断报错面板。

```bash
# 导入原始归档包到 .trace/TRACE_*
python3 scripts/import_trace_bundle.py /path/to/traces.zip

# 导出独立离线静态 HTML 报告
python3 scripts/build_report.py --config examples/manifest.json --out-html examples/report.html
```
