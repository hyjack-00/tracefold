---
name: tracefold
description: Standardize Agent traces, perform multi-level semantic clustering into overlay.json, and store/serve them in TraceFold.
---

# Agent Trace 语义聚类与可视化

## 工作流

按以下三步将原始会话 Trace 转为可交互的多级语义视图：

1. **接口转换**：原始会话 → 标准化 `AgentTraceDocument`（存入 `.trace/TRACE_<名称>/raw/` 与 `normalized/`）。
2. **多级语义聚类**：Analyzer 读取标准化 Span，按语义生成 `overlay.json`，经 `build_report.py --strict` 合成为 `aggregated/trace.json`，并通过 `check_semantic_quality.py` 校验（退出码 `0`）。
3. **存储与服务**：启动 `server.py --port 23333`，按需分层加载语义视图与原始数据。

---

## 1. Trace 接口转换

- **内置适配器**：Codex（`tracefold/adapters/codex.py`）、Claude Code（`tracefold/adapters/claude_code.py`）；其他 Harness 按 `schemas/trace_schema.json` 转换或扩展 `tracefold/adapters/hy_generic.py`。
- **无损与原子拆解**：保留原始工具调用不删除；复合命令拆解结果挂载在原 Span 的 `atomic_ops[]` 下，聚类阶段按需引用 `sp_xxxx` 或 `sp_xxxx#opN`。
- **生成标准化文档**：
  ```bash
  python3 scripts/build_report.py --trace <raw.jsonl> \
    --out-json .trace/TRACE_demo/normalized/trace.json --out-html /tmp/preview.html
  ```
  未提供 `--overlay` 时仅生成不含语义文本的空骨架，供下一步读取 `spans[]` 做语义聚类。

---

## 2. 多级语义聚类

### 2.1 三级语义体系

本工具采用 **「L1 阶段 → L2 任务 → L3 意图 → 原始 Trace」** 的多级语义抽象体系，自底向上将碎片化的工具调用与对话压缩为清晰可读的叙事树：

- **L1（阶段 / Phase）**：宏观里程碑，回答「整个会话分哪几个大阶段」（如「拉取仓库」「实验准备」「运行实验」「撰写文档」），前端默认展示标题与两行概述。
- **L2（任务 / Task）**：阶段内的关键子任务，回答「该阶段具体完成了哪几件事」。
- **L3（意图 / Intent）**：最细粒度的语义单元，将连续针对同一目标的多次探测、轮询或修改合并为一条有明确目标与结论的意图，直接向下映射到 `原始 Trace` 中的连续 Span 区间。
- **超长会话扩展**：默认使用 3 级语义层；若单条 Trace 规模极大（如上千条 Span），可按需扩展至 4 级。

### 2.2 Scope 与分析视角

- **一条 Trace 只讲一个可命名的问题**：若切片包含多个 `case_ids` / issue，先选定主 case 写入 `title` 与 `subtitle`，并在摘要中声明排除项（如「本切片含 ops-math-681，未纳入本线程」）。
- **无 user 消息的 Trace**：工具输出为主时，从命令与输出中还原意图，按实际目标分组。
- **场景（`scenario`）**：选最接近的主线作为叙事检查表（选不出用 `general`）：

| scenario | 叙事主线 | 必须落到 |
| --- | --- | --- |
| `fault_reproduction` | 复现 → 假设排查 → 根因 → 修复 → 回归 | issue、期望 vs 实际、错误签名、根因文件、回归结果 |
| `debugging` | 症状/日志 → 复现 → 假设 → 定位 → 修复 → 验证 | 现场证据、排除项、根因、验证结果 |
| `performance_optimization` | 基线 → profile 瓶颈 → 优化 → 对照 → 收益 | 基线指标、profile 证据、实验组、收益数字 |
| `feature_implementation` | 需求拆解 → 设计 → 实现 → 测试 → 交付 | 需求边界、关键设计、改动文件、验收结果 |
| `refactoring_migration` | 现状与约束 → 影响面 → 改造 → 兼容验证 → 回滚 | 旧/新路径、迁移范围、兼容矩阵、回滚方式 |
| `environment_setup` | 依赖版本 → 安装配置 → 连通验证 → 固化脚本 | 版本、配置文件、验证命令、可复用脚本 |
| `research_reproduction` | 目标 → 环境 → 复现 → 偏差分析 → 结论 | 论文/仓库、基线、复现命令、偏差、结论 |
| `code_review_audit` | 范围 → 规则/风险 → 发现 → 建议 → 复核 | 审查范围、规则依据、证据、风险等级 |
| `data_analysis` | 问题与口径 → 探索 → 验证 → 结论与产物 | 数据源、口径、方法、结果、产物 |
| `ui_iteration` | 需求/参考 → 设计 → 实现 → 视觉交互验证 | 参考图、交互改动、验收结论 |
| `general` | 按实际目标自然分组 | 每节点仍须满足 2.4 四问 |

### 2.3 参考粒度与规模示例（无硬性数量限制）

不设死板的数量上限，优先按**真实语义边界**自然划分，以下规模仅作参考，由 Agent 自主把握：

- **中等会话（约 200 条原始 Span）**：参考聚为 **3–6 个 L1 阶段**、**10-20 个 L2 任务**、**20-60 个 L3 意图**。
- **较短会话（约 60–80 条原始 Span）**：参考聚为 **2–3 个 L1 阶段**、**4–6 个 L2 任务**、**10–20 个 L3 意图**。
- **经验体感**：每个父节点通常挂 **2–4 个子节点**最易阅读；约 **8–12 条原始 Span** 可自然聚为 1 个 L3 意图。
- **合并与用户参与**：连续针对同一目标的只读探索、轮询等待或同类微调合并为一个 L3；用户中途消息保留为 `actor: "user"`，包含用户参与的上层标为 `actor: "mixed"`。
- **空上下文 Subagent**：长 Trace 建议启动独立空上下文 Subagent 执行聚类，输入包含：标准化 Span 列表（命令、输出摘要、状态、时间）、本节规则、`overlay.json` 结构，以及通过 `check_semantic_quality.py` 的硬性要求。

### 2.4 节点内容质量

每个节点须独立回答四问：**对象**（仓库/文件/符号/命令）、**证据**（错误码/日志/指标/diff）、**判断**（确认或排除了什么）、**结果**（改动与验证状态）。答不上来则合并节点或回读原始 Span 补事实。

- **`title`**：`具体动作 + 具体对象/现象/目的`，7–15 字，不截断、不加省略号或阶段编号（前端自动渲染 `#1`）。标题中的对象必须真实出现在该节点引用的 `span_refs` 中。
  - 正例：`评估选题并起草项目提案`、`等待工具链与镜像构建完成`、`改造项目配置以支持私有链`
- **`summary`**：1–3 句完整描述，至少包含一个具体事实（文件/符号、命令、错误码或指标），不用 `→`/`；` 拼接子标题。
- **`bullets[]`**：证据链，列关键命令、报错、对照结果或代码改动，不复述标题。
- **`outcome`**：结论 + 验证状态（如「确认根因在 `xxx.cpp` 的 tiling 边界；修复后 12/12 用例通过」），不用子项计数或耗时充数。
- **`category`**：L3 节点专用的意图分类，稳定取值：`explore`、`plan`、`edit`、`execute`、`profile`、`verify`、`debug`、`user_input`、`wait`、`synthesize`。仅用于 L3 卡片的类型标签，不可充当标题或摘要。


### 2.5 Overlay、元信息与校验

- **核心字段**：`overlay.json` 顶层声明 `title`、`subtitle`、`scenario`、`harness`、`model`、`analyzer`、`depth`、`level_labels`、`nodes[]`；每个节点含 `node_id`、`level`、`parent_id`、`title`、`summary`、`bullets`、`outcome`、`actor`、`category`、`status`、`span_refs`（`order` 与 `children_ids` 由构建脚本按顺序/`parent_id` 重建，可省略）。
- **原始模型 vs Analyzer**：`model` 记录产生原始 Trace 的模型，`analyzer` 记录执行语义聚类的 Agent/模型（如 `{"harness":"agy","model":"gemini-4-neon","label":"Gemini 4 Neon (Low)"}`），两者分开填写，前端独立展示。
- **构建与质量门禁**：
  ```bash
  python3 scripts/build_report.py --trace <raw.jsonl> --overlay overlay.json \
    --scenario fault_reproduction --strict \
    --analyzer-harness agy --analyzer-model gemini-4-neon \
    --out-json .trace/TRACE_demo/aggregated/trace.json --out-html /tmp/preview.html

  python3 scripts/check_semantic_quality.py .trace/TRACE_demo/aggregated/trace.json
  ```
  `--strict` 与 `check_semantic_quality.py` 退出码为 `0` 才算聚类完成；批量检查可用 `--store .trace`。

---

## 3. 存储与服务

- **目录结构**（`.trace/` 已加入 `.gitignore`）：
  ```text
  .trace/
  ├── TRACE_my-session/          # 根目录直接平铺
  │   ├── raw/                   # 原始未修改 Trace
  │   ├── normalized/            # 标准化 JSON
  │   ├── aggregated/trace.json  # 语义聚合最终稿（服务优先加载）
  │   └── manifest.json          # title、scenario、harness、model、analyzer
  └── fault-cases/               # 非 TRACE_ 开头的一级目录 = 侧边栏分组
      └── TRACE_build-fix/
  ```
- **启动按需加载服务（默认端口 23333）**：
  ```bash
  python3 server.py --port 23333
  ```
  访问 `http://<host>:23333`：首屏仅加载列表（`/api/traces`）；点击 Trace 先取 `layer=semantic`（meta + hierarchy），随后后台加载 `layer=raw`，打开 `T Tool` 时才按需请求 `layer=tools`。
- **离线快照模式（可选）**：
  - `python3 server.py --snapshot`：生成内嵌全部 Trace 的 `report.html`（默认每 2s 监听 `.trace/` 自动刷新，可用 `--refresh-interval 0` 关闭）。
  - `curl -X POST http://<host>:23333/api/refresh`：快照模式下立即重建。
