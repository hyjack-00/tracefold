---
name: agent-trace-viz
description: Standardize multi-harness Agent traces (Codex, Claude Code, HY/Multica), perform multi-level semantic intent aggregation (L1→L2→L3/L4), and render an interactive static HTML visualization report.
---

# Agent Trace 语义聚合与可视化 Skill

本 Skill 指导 Agent 将任意受支持 Harness 的原始 Trace 转换为统一标准格式，完成面向人类理解的多级语义聚合，并注入静态 HTML 模板生成可交互分析报告。

---

## 一、Trace 标准化接口与迁移（Trace Normalization）

1. **统一标准**：所有 Trace 均通过 `adapters/` 规范化为 `schemas/trace_schema.json` 定义的 `AgentTraceDocument`（兼容 OpenTelemetry GenAI / OpenInference 语义，同时通过 `raw_meta` 与 `extensions` 无损保留原始字段）。
2. **支持的 Harness**：
   - **Codex**（`adapters/codex.py`）：自动解析 `session_meta`、`turn_context`、`response_item`（含 JS-repl 复合 `exec` 拆解）与 `token_usage_record`。
   - **Claude Code / Multica**（`adapters/claude_code.py`）：配对 `tool_use` / `tool_result`，提取 `thinking` 与 `cost-state`。
   - **HY / 通用 JSONL**（`adapters/hy_generic.py`）：兼容 OpenInference、OTel Span 与通用对话工具日志；接入新 Harness 时，优先复用 `adapters/base.py` 的时间戳、截断与原子命令拆解能力。
3. **原子拆解（1-to-Many）**：单条工具调用若在一条命令中串联了多个独立动作（如 `&&`、多行脚本或 Codex 多 `tools.*` 调用），适配器会拆分为 `atomic_ops[]`（`sp_0001#op0`, `sp_0001#op1`），语义聚合时可按需精细引用。

---

## 二、多级语义聚合指引（Semantic Aggregation）

聚合的目标不是机械罗列工具调用，而是还原 **「Agent 在做什么、中途用户如何介入、每个阶段产出了什么结论、耗时花在哪里」**。

### 2.1 层级与数量法则（10x 指数判别）
- 默认采用 **3 级聚合**（最小不少于 3 级）：
  - **L1（顶层阶段）**：≤ 10 个
  - **L2（二级任务）**：≤ 100 个
  - **L3（三级意图 / Intent）**：≤ 1000 个
  - 若原始有效操作超过 1000 条（如数千轮长任务），自动启用 **L4（≤ 10000）**。
- **认知上限**：任意父节点展开后的直接子节点数量 **不超过 20 个**。

### 2.2 节点撰写规范
- **短标题（`title`）**：聚焦「在哪里干什么」，建议 **7–12 字**（参考上限 15 字，硬上限 20 字），确保在 1/3 页面宽度内单行/最多两行完整可读。
- **可展开详情**：
  - `summary`：一句话完整说明该 Intent/阶段的目标与上下文。
  - `bullets[]`：该短标题概括的具体子动作列表。
  - `outcome`：明确的**结果/结论分析**（如定位的根因、验证是否通过、关键数据变化）。
- **用户参与建模**：中途用户消息不可吞没，作为 `actor: "user"` 保留在 L3，上层汇总标为 `actor: "mixed"`。
- **多对多映射**：连续同类探测聚拢为一个 Intent（Many-to-One）；单条复合命令跨多个意图时通过 `sp_xxxx#opN` 拆解归属（One-to-Many）。

### 2.3 场景分析透镜
- **历史故障复现（`scenario: "fault_reproduction"`）**：
  - 重点勾勒 `现象复现 → 假设排查 → 根因定位 → 修复实施 → 回归验证` 脉络；
  - 标注报错节点（`status: "error"`），在 `outcome` 中写明报错特征、根因与验证结论。
- **性能优化（`scenario: "performance_optimization"`）**：
  - 重点勾勒 `环境与基线 → 瓶颈识别 → 优化/实验调整 → 对照评估 → 收益总结` 脉络；
  - 在 `metrics` 字段沉淀关键指标（如耗时占比、吞吐、延迟、通过率），突出最大耗时瓶颈阶段。

---

## 三、前端模板渲染与自检（HTML Rendering）

1. **生成静态报告**：
   - 将多条 Trace 及其可选语义 Overlay 写入 manifest JSON，执行：
     ```bash
     python3 scripts/build_report.py --config examples/manifest.json --out-html examples/report.html
     ```
   - 模板 `template/trace_viewer.html` 自动提供：顶部元信息与悬浮总览时间轴、左侧平铺多 Trace 切换、左/中/右三栏思维导图流（非线性 1×–3× 耗时高度 + 右侧纯红透明度耗时条 + 血缘高亮）、顶层阶段精简模式与开源风格的原始 Trace 模式。
2. **渲染验证**：
   - 使用 `scripts/capture_screenshots.py <report.html> --suite` 截取核心视图，检查是否存在文字截断、连线错位、空态异常或超长标题。
