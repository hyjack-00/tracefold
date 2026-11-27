---
name: agent-trace-viz
description: Standardize Agent traces, perform 10x multi-level semantic compression & intent aggregation, and store/render them in the Agent Trace Viz service.
---

# Agent Trace 语义聚合与可视化 Skill

本 Skill 指导 Agent 将原始会话 Trace 转化为面向人类理解的多级语义视图，并存入 `.trace/TRACE_*` 供前端服务查看。

---

## 1. Trace 存储与标准化接入

- **统一存储目录**：`.trace/`（受 `.gitignore` 忽略）。
  - 每个 Trace 以 **`TRACE_<名称>`** 文件夹独立存放，保留原始数据不丢失：
    ```text
    .trace/
    ├── TRACE_my-session/          # 直接平铺展示
    │   ├── raw/                   # 原始未修改 Trace
    │   ├── normalized/            # 标准化 AgentTraceDocument JSON
    │   ├── aggregated/            # 语义聚合后的最终 JSON（服务优先加载）
    │   └── manifest.json          # 标题、scenario、harness 等元信息
    └── fault-cases/               # 非 TRACE_ 开头的一级目录 = 可折叠分组
        └── TRACE_build-fix/
    ```
- **内置自动转换的 Harness**：
  - **Codex**（`adapters/codex.py`）
  - **Claude Code**（`adapters/claude_code.py`）
  - 其他 Harness 格式可由 Agent 按 `schemas/trace_schema.json` 自行转换（或扩展 `adapters/hy_generic.py`）。
- **无损原则与原子拆解**：迁移原始 Trace 时不删除原始工具调用；复合命令拆解结果作为 `atomic_ops[]` 挂载在原 Span 下（前端以紧凑多行展示），聚合阶段再按需引用 `sp_xxxx` 或 `sp_xxxx#opN`。

---

## 2. 语义压缩与多级聚合规则

### 2.1 层级与 10 倍数量上限（含推荐压缩比）
- **10 倍指数上限**（默认 3 级语义 + 原始 Trace）：
  - **L1（顶层阶段）**：≤ 10 个
  - **L2（二级任务 / 子阶段）**：≤ 100 个
  - **L3（三级意图 / Intent）**：≤ 1000 个（超过 1000 条有效操作时可扩展至 4 级）
- **经验压缩比参考**（避免过度切碎）：
  - 约 **8–12 条工具/原始 Span → 1 个 L3 意图**；
  - 约 **2–3 个 L3 意图 → 1 个 L2 任务**；
  - 约 **2–3 个 L2 任务（或 ~60–80 条原始 Span）→ 1 个 L1 阶段**（例如 ~80 条 Span 的短 Trace 聚为 1–2 个 L1 阶段即可，~250 条 Span 聚为 3–5 个 L1 阶段）。
- **相邻合并**：将连续针对同一目标的只读探索、反复轮询等待或同类微调合并为一个语义意图，消除工具噪声。
- **用户参与**：中途用户消息作为 `actor: "user"` 保留在意图层，上层阶段标为 `actor: "mixed"`。

### 2.2 节点内容规范与 Subagent 聚类建议
- **每个父节点建议 3–4 个子节点**：保持树结构均衡紧凑，避免无意义的过度细分。
- **短标题（`title`）**：软限制 7–15 字，**严禁截断或省略号**；**不要在标题中写「阶段1」「Step 1」等编号**（前端已自动渲染 `#1` 序号）。
- **使用空上下文 Subagent 聚类**：对长 Trace 做语义聚类时，建议启动独立空上下文 Subagent 阅读标准化后的原始 Span 列表，按本 Skill 规则从头生成 `overlay.json`，避免受前序对话偏见影响。
- **可展开详情**：
  - `summary`：做了什么（完整上下文描述）。
  - `bullets[]`：关键子动作列表。
  - `outcome`：结果与结论分析（报错根因、验证是否通过、核心指标变化）。
- **参考分类（`category`，软参考，由 Agent 自主判定）**：
  - 推荐参考值：`explore`（探索定位）、`plan`（分析规划）、`edit`（修改编辑）、`execute`（执行构建）、`profile`（性能测量/压测）、`verify`（验证回归）、`debug`（排障定位）、`user_input`（用户输入）、`wait`（等待轮询）、`synthesize`（总结回复）。不强制限定，按语义自然归类即可。

### 2.3 常用分析视角
- **历史故障复现（`fault_reproduction`）**：突出 `现象复现 → 假设排查 → 根因定位 → 修复实施 → 回归验证`。
- **性能优化（`performance_optimization`）**：突出 `基线测量 → 瓶颈定位（profile）→ 优化手段 → 对照验证 → 收益结论`。

---

## 3. 执行与查看

1. **标准化并生成基线**：
   ```bash
   python3 scripts/build_report.py --trace <raw.jsonl> --out-json .trace/TRACE_demo/normalized/trace.json --out-html /tmp/preview.html
   ```
2. **编写语义 Overlay 并产出最终聚合 JSON**：
   ```bash
   python3 scripts/build_report.py --trace <raw.jsonl> --overlay overlay.json --scenario fault_reproduction --out-json .trace/TRACE_demo/aggregated/trace.json --out-html /tmp/preview.html
   ```
3. **启动远程查看服务（23333 端口）**：
   ```bash
   python3 server.py --port 23333
   ```
   打开 `http://<host>:23333` 即可在统一画布中查看全部 `.trace/` 与示例 Trace。
