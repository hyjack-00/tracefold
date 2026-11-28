# Agent Trace 语义可视化与多级聚合系统 — 架构与方案设计文档 (Design)

> 版本：v2.0  
> 对应需求：[REQUIREMENTS.md](REQUIREMENTS.md)
>
> 注：本文记录重构前布局，部分目录/端口沿用当时命名；当前实现见根目录 `README.md` 与 `tracefold/`。

---

## 1. 系统总览与架构

系统采用 **「标准化接入 → 原子拆解 → 语义多级聚合 → 静态模板渲染」** 四段式管线，并以 **Skill** 形式向 Agent 暴露方法论、工具脚本与前端模板：

```
┌─────────────────────────────────────────────────────────────────────────┐
│                       Raw Harness Trace Sources                         │
│   Codex (.jsonl)   │   Claude Code (.jsonl)   │   HY / Multica / OTel   │
└──────────┬─────────┴────────────┬─────────────┴────────────┬────────────┘
           │                      │                          │
           ▼                      ▼                          ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                Layer 1: Unified Trace Adapters (Python)                 │
│  • 统一标准 Schema (参考 OTel GenAI + OpenInference)                     │
│  • 无损保留 raw / extensions / usage / reasoning / timestamps           │
│  • 复合命令原子化拆解 (Atomic Operations: 1 tool -> N atomic_ops)        │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│            Layer 2: Multi-Level Semantic Aggregation (Agent/Rule)       │
│  • 10x 指数层级约束: L1(≤10) → L2(≤100) → L3(≤1000) [→ L4(≤10000)]      │
│  • 支持 Tool↔Intent 多对多映射 (合并 + 拆解) & 用户参与节点建模           │
│  • 短标题(7–15字) + 展开详情 + 结果分析(Outcome) + 场景透镜               │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│           Layer 3: Self-Contained Static HTML Visualizer                │
│  • 顶部元信息栏 + 悬浮全局时间轴 (Overview Timeline Scrubber)            │
│  • 左侧平铺多 Trace 切换栏                                               │
│  • 主画布: 左/中/右三栏思维导图流 + SVG 贝塞尔连线 + 红色耗时热力条       │
│  • 视图切换: 3级语义流 / 顶层精简模式 / Raw Trace 原始开源风格视图        │
└─────────────────────────────────────────────────────────────────────────┘
```

### 仓库目录结构

```text
agent_trace_viz/
├── docs/
│   ├── REQUIREMENTS.md          # 需求文档
│   ├── DESIGN.md                # 本设计文档（含自主决策清单）
│   └── ITERATION_LOG.md         # 20+ 轮迭代与多视角审查日志
├── schemas/
│   └── trace_schema.json        # 统一 Trace + 多级语义聚合 JSON Schema
├── adapters/
│   ├── __init__.py              # Adapter 注册表与自动格式嗅探
│   ├── base.py                  # Unified Trace 数据结构与原子命令拆解器
│   ├── codex.py                 # Codex rollout JSONL 适配器
│   ├── claude_code.py           # Claude Code / Multica JSONL 适配器
│   └── hy_generic.py            # HY / OpenInference / 通用 JSONL 适配器
├── aggregator/
│   ├── __init__.py
│   ├── hierarchy.py             # 10x 指数层级判别、校验器与基线自动聚合引擎
│   └── semantic_merge.py        # Agent 语义标注合并与完整性校验工具
├── template/
│   └── trace_viewer.html        # 自包含单文件静态 HTML 前端模板
├── scripts/
│   ├── build_report.py          # CLI: 标准化 -> 聚合 -> 注入模板生成 HTML
│   └── capture_screenshots.py   # 无头 Chromium 自动化截图与交互验证脚本
├── skills/
│   └── agent-trace-viz/
│       └── SKILL.md             # 精简、不过拟合的 Agent Skill 指导文档
├── examples/                    # 基于本机真实 Session 生成的标准化数据与报告
├── tests/                       # 单元测试与 Schema/约束校验测试
└── screenshots/                 # 迭代视觉审查截图（按需留存）
```

---

## 2. 标准化 Trace 接口设计（Unified Trace Schema）

参考 **OpenTelemetry GenAI Semantic Conventions (`gen_ai.*`)** 与 **OpenInference (`openinference.span.kind`)**，设计 `AgentTraceDocument`（详见 `schemas/trace_schema.json`），核心包含两大部分：

### 2.1 原始层（Raw Layer — 无损保留）
- **`meta`**：`trace_id`, `title`, `harness` (`codex` | `claude_code` | `hy` | `generic`), `scenario` (`fault_reproduction` | `performance_optimization` | `general`), `model`, `cwd`, `started_at`, `ended_at`, `duration_ms`, `usage` (`input_tokens`, `output_tokens`, `cached_tokens`, `reasoning_tokens`, `cost_usd`), `raw_meta`（完整保留源 Harness 元信息）。
- **`spans[]`**（有序原始执行单元，对应 OTel Span）：
  - `span_id`, `parent_span_id`, `turn_index`, `kind` (`user` | `assistant` | `reasoning` | `tool` | `system` | `wait`)
  - `name`（如工具名 `exec`、`Bash`、`Read` 或 `user_message`）
  - `started_at`, `ended_at`, `duration_ms`, `status` (`ok` | `error` | `aborted` | `running`)
  - `input`, `output`, `reasoning_summary`, `token_usage`
  - `atomic_ops[]`：当单条 `tool` Span 为复合命令（例如 `cd repo && make clean && make test`）时，适配器自动拆解出的原子操作列表 `{op_id, index, verb, target, command, category}`，允许后续 L3 Intent 引用到具体 `op_id`（实现 **1-to-Many 拆解**）。
  - `raw` / `extensions`：保留源格式独有字段（如 Codex 的 `call_id`、`sandbox_policy`、`ordinal`；Claude Code 的 `uuid`、`parentUuid`、`isSidechain`、`cost-state`），确保迁移无信息丢失。

### 2.2 语义聚合层（Semantic Layer）
- **`hierarchy`**：
  - `depth`：实际聚合层数（默认 `3`，当原始有效操作 > 1000 时自动扩展为 `4`）。
  - `level_labels`：如 `["阶段 (L1)", "任务 (L2)", "意图 (L3)"]`。
  - `nodes[]`（统一节点数组，按 `level` 分层与时间序排列）：
    - `node_id`, `level` (`1` | `2` | `3` | `4`), `parent_id`, `children_ids[]`
    - `title`：简短标题（建议 7–8 字，参考 ≤ 15 字，硬上限 ≤ 20 字）
    - `summary`：完整意图描述（点击下拉展开展示）
    - `bullets[]`：该节点汇总的子句列表（展示其涵盖的具体动作脉络）
    - `outcome`：结果/结论分析（如「定位到 XeLaTeX 字体路径缺失」「吞吐提升 1.42x」）
    - `actor`：`agent` | `user` | `mixed`（显式标识中途用户参与节点）
    - `category`：`explore` | `plan` | `edit` | `execute` | `verify` | `debug` | `optimize` | `user_input` | `wait` | `synthesize`
    - `started_at`, `ended_at`, `duration_ms`
    - `span_refs[]`：关联的原始 `span_id` 或 `span_id#op_id` 列表（支持多对多映射！）
    - `status`：`ok` | `error` | `partial` | `aborted`
    - `metrics`：可选场景指标（如误差、延迟、吞吐、通过率等）

---

## 3. 多级语义聚合规则与算法

### 3.1 指数层级确定性判别（10x Scale Rule）
设有效原子操作与用户节点总数为 $N$：
- **基础配置**：最小 3 级（L1 / L2 / L3）。
- **数量上限**：
  - $L_1 \le 10$
  - $L_2 \le 100$
  - $L_3 \le 1000$
  - 若 $N > 1000$（如 5000 轮长任务），自动启用 4 级：$L_1 \le 10, L_2 \le 100, L_3 \le 1000, L_4 \le 10000$。
- **单父节点扇出上限**：任意父节点下直接子节点数 $\le 20$，确保任何一次展开均在人类单屏工作记忆范围内。

### 3.2 工具 ↔ Intent 的多对多映射
1. **Many-to-One（聚拢）**：连续针对同一目标的只读探测（如连续 `ls` + `rg` + `sed` 查看同一脚本）聚合为单个 L3 Intent（如「排查构建脚本逻辑」）。
2. **One-to-Many（拆解）**：单个复合 Shell 命令同时做「修改配置 + 重新编译 + 跑测试」时，先通过 `atomic_ops` 拆解，再分别归属到不同的 L3 Intent，并按子句比例/估计权重分摊耗时。
3. **User Intervention（用户参与）**：中途用户消息作为 `actor: "user"` 的独立 L3 Intent 保留，并在 L2/L1 聚合时以 `actor: "mixed"` 或专属「用户反馈与纠偏」阶段呈现，绝不吞没用户意图。

### 3.3 两种核心场景透镜
- **历史故障复现（Fault Reproduction）**：聚合叙事优先突出 `现象复现 → 假设排查 → 根因定位 → 修复实施 → 回归验证`，并在节点 `outcome` 中强制沉淀「报错信息 / 验证是否通过」。
- **性能优化（Performance Optimization）**：聚合叙事优先突出 `环境与基线 → 热点/瓶颈分析 → 方案实现 → 对比压测 → 收益总结`，并在节点 `metrics` / `outcome` 中沉淀关键数据指标。

---

## 4. 前端可视化设计（借鉴开源 + 语义创新）

### 4.1 视觉风格定位
借鉴 **Langfuse**（高密度信息排版、柔和中性浅灰/洁白表面、精致细边框、清晰元数据徽章）与 **Arize Phoenix**（顶部悬浮时间轴缩略条、Span 类型色彩语义、Raw Trace 树状+详情抽屉）的设计语言，采用 **清爽明亮的现代工程美学（Light Studio Theme）**：
- 画布底色 `#F8FAFC`，卡片纯白 `#FFFFFF`，细边框 `#E2E8F0`，文字主色 `#0F172A` / 次色 `#475569` / 弱化 `#94A3B8`。
- 节点左侧极细角色色条区分 `user`（靛蓝 `#6366F1`）、`debug/error`（琥珀/珊瑚）、`verify`（青绿）、`optimize`（紫罗兰）、`explore`（石板蓝）。

### 4.2 核心视觉编码
1. **非线性有上限节点高度**：
   给定节点耗时 $d$（ms）和同层级参考基准 $d_{ref}$（采用同级耗时 P75 或中位数的 2 倍，避免极端值压缩全部节点）：
   $$h(d) = h_{base} \cdot \left(1 + 2 \cdot \frac{\ln(1 + d / d_{ref})}{\ln(1 + d_{max} / d_{ref})}\right)$$
   其中 $h_{base} = 46\text{px}$，硬上限 $h_{max} = 3 \times h_{base} = 138\text{px}$（严格满足「最长 3 倍、绝不失控」的要求）。
2. **右侧纯红透明度耗时条（无红绿渐变）**：
   - 节点右侧内置 `4px` 宽圆角竖条，颜色固定为 `rgba(220, 38, 38, alpha)`，其中 $\alpha \in [0.06, 0.92]$ 随归一化耗时平滑递增——耗时越久越红、越快越接近透明。
   - 紧邻竖条内侧以 `10px`、`opacity: 0.45` 的等宽数字显示精确耗时（如 `14.2s`、`3m 12s`）。
3. **三栏思维导图连线（L1 → L2 → L3）**：
   - 使用绝对定位覆盖层 `<svg>` 动态绘制三次贝塞尔曲线（Cubic Bézier），连接父节点右中锚点与子节点左中锚点。
   - 默认连线为柔和浅灰（`#CBD5E1`），鼠标悬停或选中任意节点时，高亮整条血缘路径（上游祖先 + 下游后代）并柔化无关节点。
4. **顶部悬浮总览时间轴（Overview Timeline）**：
   - 位于顶栏下方，按真实时间占比横向绘制 L1 阶段色块与耗时热力密度，支持点击直接定位滚动到对应阶段，以及显示当前可视视口范围。
5. **三种视图模式自由切换**：
   - **`Semantic 3-Col`（默认）**：左(L1) / 中(L2) / 右(L3) 三栏思维导图流（若为 4 级则提供层级窗口滑动器 `L1–L3` / `L2–L4`）。
   - **`L1 Compact`（顶层精简模式）**：隐藏 L2/L3，仅保留 L1 阶段紧密纵向串联，居中呈现宏观执行脉络、右侧红条耗时分布与阶段结果摘要。
   - **`Raw Trace`（原始开源风格模式）**：收起全部语义聚合层，展示与 Langfuse / Phoenix 一致的原始调用流列表（Turn、Reasoning、Tool Call、Tool Output、User Message）+ 右侧 Inspector 详情面板（支持切换 Formatted / Raw JSON）。
6. **节点内联下拉展开 + 原始关联跳转**：
   - 点击任意语义节点的展开按钮，平滑下拉显示：完整 Intent 描述、子句列表（`bullets`）、结果分析（`outcome`）、以及关联的原始 Span 胶囊标签（点击可直接跳至 Raw Trace 对应位置查看原始输入输出）。

---

## 5. Skill 设计原则

`SKILL.md` / `SKILL.zh-CN.md` 严格遵循「**简洁、顶层指引、不过拟合**」原则，分为三部分：
1. **Trace 接入与迁移**：如何调用 `adapters/` 自动识别或扩展新 Harness 格式，生成标准 JSON。
2. **语义聚合指引**：10x 层级法则、多对多拆解/聚合原则、短标题与结果分析规范，以及「历史故障复现」与「性能优化」两套轻量分析视角。
3. **模板渲染与自检**：如何将聚合结果注入 `template/trace_viewer.html` 生成多 Trace 静态 HTML，并用无头浏览器/校验脚本验证渲染效果。

---

## 6. 验证与 20+ 轮迭代策略

1. **真实 Trace 样本集**（全部打包进同一个多 Trace 静态 HTML 报告）：
   - **Trace 1（历史故障复现）**：Codex 真实会话 `rollout-2026-11-11T13-29-19`（987 行，21 轮，119 次 exec + 24 次用户交互，排查并修复 `build-pdf.sh` 编译中英文简历故障）。
   - **Trace 2（性能优化/实验复现）**：Codex 真实会话 `rollout-2026-10-09T10-18-55`（1206 行，9 轮，161 次 exec + 4 次 wait，复现 *CPElide: Efficient Multi-Chiplet GPU Implicit Synchronization* 论文主实验与性能同步指标）。
   - **Trace 3（多 Harness 兼容验证 — Claude Code + Multica）**：Claude Code 真实会话 `7a11013d-e3a1-4173-ba54-9fba2ff5f224.jsonl`（Multica 调度执行的代理节点分类任务）。
2. **自动化测试 + 无头浏览器视觉审查闭环**：
   - 单元测试覆盖：Codex / Claude Code / HY 适配器、复合命令拆解、10x 层级约束校验、JSON Schema 校验。
   - 使用本机 Chromium Headless 截取多种视图状态（默认三栏、节点展开、血缘高亮、L1 精简模式、Raw Trace 模式、Trace 切换、窄屏适配），由独立 Sub-agent 读图评审并驱动迭代优化。

---

## 7. 自主决策与待确认项 (Unrequested Decisions & Open Assumptions)

> 以下列出在需求中未明确限定、由开发者在设计与实现过程中自主做出的技术/产品决策，以及您可能会持有不同意见的点，供最终审查时重点确认：

| # | 决策项 | 本方案的选择 | 备选方案 / 您可能不同意的原因 |
|---|---|---|---|
| 1 | **默认视觉主题（亮色 vs 暗色）** | 默认采用 **亮色 Studio 主题**（浅灰底 + 纯白卡片，贴近 Langfuse 默认风格），并提供右上角一键切换暗色模式？*(注：先打磨到极致的单一亮色主题，再视迭代情况决定是否加暗色切换)* | 开发者工具中不少用户偏好纯暗色（Dark Mode，如 Arize Phoenix / Jaeger 暗色主题）。 |
| 2 | **节点非线性高度计算公式** | 采用对数有界映射 $h(d) = h_{base} \cdot (1 + 2 \cdot \frac{\ln(1+d/d_{ref})}{\ln(1+d_{max}/d_{ref})})$，基准高度 `46px`、上限 `138px`（精确 3×），参考点 $d_{ref}$ 取同级 P75。 | 也可用双曲正切 `tanh` 或指数饱和 `1 - exp(-d/τ)`；不同函数对中等耗时（如 5s vs 30s）的视觉区分度略有差异。 |
| 3 | **三栏垂直对齐与空间排布策略** | 采用 **按父子重心对齐 + 防重叠紧凑排布**（L3 紧凑纵向堆叠，L2 对齐其子 L3 的垂直中心区间，L1 对齐其子 L2 的垂直中心区间，同时允许通过父级高度覆盖子级跨度或保持独立卡片高度 + 贝塞尔连线）。 | 另一种做法是「瀑布流绝对时间坐标对齐」（甘特图纵轴），但当存在极长等待（如 `wait` 10 分钟）时会产生大段空白；当前选择了语义紧凑优先、耗时通过「高度 + 红条 + 顶部时间轴」三重编码表达。 |
| 4 | **无真实耗时字段时的兜底估算** | Codex 原始日志中部分 `reasoning` 或 `message` 仅有单点 `timestamp` 而无独立 `duration_ms`，适配器采用「相邻事件时间戳差值」计算耗时，并对工具调用通过 `call_id` 精确配对 `call` 与 `output` 时间戳；单条复合命令拆分后按子命令数量均分（或按命令类型加权）耗时。 | 如果您希望严格区分「LLM 思考耗时」与「工具执行耗时」并在缺失时显示 `N/A` 而非估算差值，可以关闭差值兜底。 |
| 5 | **原始 Raw Trace 数据的体积裁剪策略** | 真实 Codex 长会话原始 JSONL 达 1.6MB–2.6MB（含大量 `world_state`、加密 `encrypted_content` 和超长终端输出）。为了保证静态 HTML 单文件流畅打开（< 2MB），默认在 `raw_extensions` 中剔除无语义价值的 `encrypted_content` 二进制密文并对单条超过 8KB 的工具输出做可展开截断保留头尾，同时保留完整结构与关键上下文。 | 如果需要 100% 字节级原样嵌入静态 HTML（包括超长 stdout/stderr 日志），可提供 `--no-truncate` CLI 参数，代价是单个 HTML 文件可能膨胀到 5MB+。 |
| 6 | **自动化基线聚合 + Agent 语义精炼双轨制** | 提供「规则/启发式基线聚合器（`aggregator/hierarchy.py`）」保证零外部 API 依赖即可离线运行跑通全流程；同时支持「Agent 语义精炼覆盖层（`semantic_merge.py`）」，由 Agent 按 Skill 指南生成高质量 7–15 字短标题、阶段划分与结果分析（本项目示例的真实 Trace 均由 Agent 深度阅读后完成高质量语义聚合）。 | 也可完全依赖外部 LLM API 在 CLI 中自动调用，但离线脚本化复用性不如「Skill 指导当前 Agent 直接分析 + 脚本渲染」模式。 |
| 7 | **HY Harness 适配器的格式假设** | 由于本机环境中未发现独立的 HY 原始日志文件，我们设计了通用的 `hy_generic.py` 适配器，兼容 OpenInference / OTel JSONL、通用 `{role, content, tool_calls, timestamp}` JSONL 以及 Multica 包装日志，并预留了清晰的字段映射表便于一键接入 HY 真实日志格式。 | 若 HY 有特定的私有字段名或二进制/SQLite 存储格式，后续只需在 `adapters/hy_generic.py` 中补充对应字段映射即可。 |
| 8 | **多 Trace 静态 HTML 的数据内嵌方式** | 将全部 Trace JSON 直接内嵌为 `<script id="trace-data" type="application/json">` 注入单文件 HTML，完全零构建依赖、双击即可离线打开，无需本地 HTTP 服务器。 | 若未来需要支持几十个超大 Trace，可演进为「HTML 壳 + 动态 fetch 外部 `.json`」模式。 |

### 8. 服务化与数据目录决策

- 服务使用 Python 标准库 `ThreadingHTTPServer`，默认监听 23333，避免新增运行时依赖。
- `.trace/TRACE_*` 是可识别的 Trace 根目录。导入器将压缩包内容完整复制到 `raw/`，并预留 `normalized/` 与 `aggregated/`，避免派生结果覆盖来源。
- 运行时只提供清单 API，报告仍由现有静态模板生成。后续若需要服务端实时聚合，可在两个派生目录上增加任务队列。
- 根目录提供英文 `SKILL.md` 与中文 `SKILL.zh-CN.md`，作为面向 Agent 的最小工作流。
