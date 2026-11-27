---
name: agent-trace-viz
description: Standardize Agent traces, perform 10x multi-level semantic compression & intent aggregation, and store/render them in the Agent Trace Viz service.
---

# Agent Trace 语义聚合与可视化 Skill

本 Skill 指导 Agent 将原始会话 Trace 转化为面向人类理解的多级语义视图，并存入 `.trace/TRACE_*` 供前端服务查看。

> **先读第 0 节。** `build_baseline_hierarchy()` 生成的是结构基线，不是语义聚合。基线只允许用于预览；`aggregated/` 里只允许放通过质量检查的人工语义层。

---

## 0. 交付判定：基线不是语义层

### 0.1 什么是基线（不合格）

基线按 category 和 span 数机械分桶，标题、摘要、结论都是占位文本。真实反例：

```text
L1 阶段1·查看与定位
   summary: 查看与定·查看 file → 查看与定·等待 poll → 执行构建·查看 prec
   outcome: 包含 3 个子项，总耗时 112.2s
```

这段文本没有回答“在查哪个算子、遇到什么现象、为什么这样判断、最后结论是什么”，信息量为零。出现以下任一特征，即视为未完成语义聚合：

- 标题是分类名或截断的分类名：`查看与定位`、`执行构建`、`查看与定·查看 f`、`任务执行`；
- 标题带阶段编号或省略号：`阶段1·…`、`Step 2`、`…`；
- summary 是子标题用 `→` / `；` 拼接；
- outcome 是 `包含 N 个子项` / `完成 N 项` / `总耗时 Xs`；
- 整条 Trace 的节点都能被同一个 category 词概括。

### 0.2 硬规则

1. **基线不进 `aggregated/`**：`build_baseline_hierarchy()` 的输出写入 `normalized/` 或 `/tmp` 预览；只有 `apply_semantic_overlay()` 的结果可以写入 `aggregated/`。
2. **provenance 必须正确**：基线层 `hierarchy.provenance = "baseline"`，人工语义层 `hierarchy.provenance = "semantic"`。检查器和 `--strict` 会据此拦截基线；前端不再展示质量标签，交付前以 checker 退出码为准。
3. **质量门禁**：写 `aggregated/` 前必须运行
   ```bash
   python3 scripts/check_semantic_quality.py .trace/TRACE_demo/aggregated/trace.json
   ```
   退出码非 0（verdict 为 `baseline` 或 `weak`）不得交付。构建时也可直接用 `--strict` 让构建失败。

---

## 1. Trace 存储与标准化接入

- **统一存储目录**：`.trace/`（受 `.gitignore` 忽略）。
  - 每个 Trace 以 **`TRACE_<名称>`** 文件夹独立存放，保留原始数据不丢失：
    ```text
    .trace/
    ├── TRACE_my-session/          # 直接平铺展示
    │   ├── raw/                   # 原始未修改 Trace
    │   ├── normalized/            # 标准化 JSON + 基线预览（非语义最终稿）
    │   ├── aggregated/            # 仅人工语义层（服务优先加载）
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

## 2. 语义质量契约（先于数量压缩）

### 2.1 每个节点必须能独立回答四个问题

把节点发给一个没看过原始 Trace 的人，对方应当能读懂：

1. **对象**：在哪个算子 / 文件 / 符号 / 命令 / 数据上动作？
2. **证据**：看到了什么错误码、日志、数值、代码差异或对照结果？
3. **判断**：因此确认或排除了什么？
4. **结果**：改了什么，验证是否通过，剩下什么风险？

四问答不上来的节点，要么合并，要么回到原始 Span 补事实，**不要用分类词填空**。

### 2.2 标题（`title`）

- 公式：**具体动作 + 具体对象 / 现象**，例如：
  - `复现 QuantBatchMatmul 精度偏差`
  - `定位 tiling 越界`
  - `修复 quant_b 参数解析`
  - `回归 bf16 用例`
- 反例：`查看与定位`、`执行构建运行`、`阶段1·查看与定位`、`查看 file`、`任务执行`。
- 长度 7–15 字，**严禁截断、省略号、阶段编号**；前端已自动渲染 `#1` 序号。
- 标题里出现的对象必须真的在该节点引用的 Span 中出现，不能从别的 case 借词。

### 2.3 `summary` / `bullets[]` / `outcome`

- **summary**：1–3 句完整描述，必须包含至少一个具体事实：issue/PR 编号、算子名、dtype/shape、文件/符号、命令、错误码、指标。
- **bullets[]**：证据链，列关键命令、报错、对照结果或代码改动；不要复述标题。
- **outcome**：结论 + 验证状态，例如「确认根因在 `xxx.cpp` 的 tiling 边界；修复后 12/12 用例通过」。
- **禁止**：用 `→` / `；` 拼接子标题充当 summary；用 `包含 N 个子项` / `总耗时` 充当 outcome；用 category 名充当标题。

### 2.4 故障复现（`fault_reproduction`）必填事实

不要只写「现象复现 → 假设排查 → 根因定位 → 修复实施 → 回归验证」这五个词，要落到事实：

| 事实 | 必须写清 | 缺失时 |
| --- | --- | --- |
| issue / PR | 编号与标题 | 写「未关联 issue」并说明来源 |
| 对象 | 算子、后端、dtype、shape / 规模、框架版本 | 写「未确认」 |
| 现象 | 期望值 vs 实际值、错误签名、失败用例 | 不得省略 |
| 复现 | 命令、环境、数据、最小输入 | 不得省略 |
| 假设 | 假设 → 实验 → 观察 → 结论 | 至少一组 |
| 根因 | 文件 / 符号 / 行 / 条件 / 提交 | 写「未定位」并说明卡点 |
| 修复 | 改动点、diff / commit、为何这样改 | 未修复则写「未修复」 |
| 回归 | 验证命令与结果（通过数/指标变化） | 未验证则写「未验证」 |

这些事实可以分布在 L1 summary、L2 bullets、L3 outcome 中，但整条 Trace 必须能拼出完整链路。**不允许用「查看与定位」「执行构建」这类分类节点冒充根因或验证。**

### 2.5 Scope：一条 Trace 只讲一个可命名的问题

- 一个 `TRACE_*` 应当对应一个明确问题。若导入的是长 session 的切片、且 Span 中出现多个 `case_ids` / issue 编号：
  - 先确定**主 case**，把主 case 写进标题与 subtitle；
  - 明确排除项（「本切片同时包含 ops-math-681，未纳入本线程」）；
  - 不要把多个 case 的工作混成「查看与定位」。
- 工具输出为主、没有 user 消息的 Trace，仍要从命令与输出中还原意图；**不要因为缺少 user turn 就退化成按 category 分桶**。

---

## 3. 结构压缩与层级

### 3.1 10 倍数量上限

- **10 倍指数上限**（默认 3 级语义 + 原始 Trace）：
  - **L1（顶层阶段）**：≤ 10 个
  - **L2（二级任务 / 子阶段）**：≤ 100 个
  - **L3（三级意图 / Intent）**：≤ 1000 个（超过 1000 条有效操作时可扩展至 4 级）
- **经验压缩比只作事后 sanity check，不是切分算法**：
  - 约 **8–12 条工具/原始 Span → 1 个 L3 意图**；
  - 约 **2–3 个 L3 意图 → 1 个 L2 任务**；
  - 约 **2–3 个 L2 任务（或 ~60–80 条原始 Span）→ 1 个 L1 阶段**。
- **先按语义分组，再看比例**：先把同一目标/同一假设/同一验证闭环的 Span 归到一起，再检查数量是否落在参考区间。禁止为了凑 8–12 条而把无关动作切进同一个意图。

### 3.2 父子结构

- 每个父节点 **2–6 个子节点**，按语义单元自然形成；不要为了「均衡」硬切成 3–4 份。
- 相邻合并：连续针对同一目标的只读探索、反复轮询等待、同类微调可以合并为一个意图。
- 用户中途消息作为 `actor: "user"` 保留在意图层，上层阶段标为 `actor: "mixed"`。

### 3.3 空上下文 Subagent 聚类

长 Trace 建议启动独立空上下文 Subagent，避免受前序对话偏见影响。给 Subagent 的输入必须包含：

1. 标准化后的 Span 列表（含命令、输出摘要、状态、时间）；
2. 本 Skill 第 2 节的质量契约与 2.4 必填事实表；
3. `overlay.json` 的 schema；
4. 明确要求：**产出后必须通过 `scripts/check_semantic_quality.py`，否则重做**。

---

## 4. 分析视角（`scenario` 参考）

先选最接近的一个；叙事主线只是检查表，不是标题模板。每一层仍要按第 2 节写具体事实。

| scenario | 叙事主线 | 必须落到 |
| --- | --- | --- |
| `fault_reproduction` | 现象复现 → 假设排查 → 根因定位 → 修复实施 → 回归验证 | issue、算子/dtype/shape、期望 vs 实际、错误签名、根因文件、修复、回归 |
| `debugging` | 症状/日志 → 复现 → 假设 → 定位 → 修复 → 验证 | 现场证据、排除项、根因、验证结果 |
| `performance_optimization` | 基线测量 → 瓶颈定位（profile）→ 优化手段 → 对照验证 → 收益结论 | 基线指标、profile 证据、实验组、收益数字 |
| `feature_implementation` | 需求拆解 → 方案设计 → 实现 → 测试 → 交付 | 需求边界、关键设计、改动文件、验收结果 |
| `refactoring_migration` | 现状与约束 → 影响面 → 分步改造 → 兼容性验证 → 回滚方案 | 旧/新路径、迁移范围、兼容矩阵、回滚方式 |
| `environment_setup` | 依赖与版本 → 安装配置 → 打通验证 → 固化脚本 | 版本、配置文件、启动/连通验证、可复用脚本 |
| `research_reproduction` | 论文/目标 → 环境 → 复现 → 偏差分析 → 结论 | 论文/仓库、基线、复现命令、偏差、结论 |
| `code_review_audit` | 审查范围 → 规则/风险 → 发现 → 修复建议 → 复核 | 审查范围、规则依据、证据、风险等级、复核 |
| `data_analysis` | 问题与口径 → 数据探索 → 验证 → 结论与产物 | 数据源、口径、方法、结果、可复现产物 |
| `ui_iteration` | 需求/参考 → 设计 → 实现 → 视觉与交互验证 | 参考图、交互改动、截图/验收结论 |
| `general` | 按实际目标分组，不强行套阶段 | 每个节点仍须满足第 2 节四问 |

选不出主线就用 `general`，不要为了套模板硬造「阶段1/阶段2」。

**意图分类（`category`）**：`explore`、`plan`、`edit`、`execute`、`profile`、`verify`、`debug`、`user_input`、`wait`、`synthesize`。它会作为 L3 意图卡右侧的类型按钮展示，因此请使用稳定的小写值；分类只描述意图类型，**不能拿来做标题或摘要**，也不要在 L1/L2 上堆分类标签。

---

## 5. 执行与查看

1. **确定 scope 并标准化**：
   ```bash
   python3 scripts/build_report.py --trace <raw.jsonl> \
     --out-json .trace/TRACE_demo/normalized/trace.json --out-html /tmp/preview.html
   ```
   此步只产出基线预览，**不要**写到 `aggregated/`。
2. **编写语义 Overlay，严格构建**：
   ```bash
   python3 scripts/build_report.py --trace <raw.jsonl> --overlay overlay.json \
     --scenario fault_reproduction --strict \
     --out-json .trace/TRACE_demo/aggregated/trace.json --out-html /tmp/preview.html
   ```
   `--strict` 会在基线或质量不达标时直接失败。
3. **单独复核语义质量**：
   ```bash
   python3 scripts/check_semantic_quality.py .trace/TRACE_demo/aggregated/trace.json
   ```
   退出码为 0 才算完成。
4. **启动远程查看服务（23333 端口）**：
   ```bash
   python3 server.py --port 23333
   ```
   打开 `http://<host>:23333` 后，页面先加载 Trace 列表；点击某条 Trace 时才请求语义层（meta + hierarchy），原始 Span 随后在后台加载，工具调用只有打开 `T Tool` 时才单独请求。内置示例同样按需加载。
   - 需要断网查看时：`python3 server.py --snapshot`（生成内嵌 `report.html`）。
   - 快照模式需要立即重建时：`curl -X POST http://<host>:23333/api/refresh`。
