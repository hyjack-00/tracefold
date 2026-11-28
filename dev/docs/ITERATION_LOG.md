# 迭代与多视角审查日志 (Iteration Log)

> 注：本日志保留当时（重构前）的目录与端口命名；当前实现见根目录 `README.md` 与 `tracefold/`。

> 本项目严格遵循「需求 → 方案设计 → 分层实现 → 真实数据验证 → 无头浏览器视觉审查 → 独立 Sub-agent 批判性 Review → 回归修复」的迭代工程流程，共完成 **21 轮**实质迭代，全程 Git 版本管理。

| 轮次 | 阶段 | 核心工作与改动 | 验证方式 | 状态 |
|---|---|---|---|---|
| 01 | 需求沉淀 | 提取全部用户需求，编写 `docs/REQUIREMENTS.md`，初始化 Git 仓库并完成首个 Commit (`989eddd`) | 需求逐条核对 | ✅ |
| 02 | 方案设计 | 编写 `docs/DESIGN.md`（含「自主决策与待确认项」章节）与 `schemas/trace_schema.json`（融合 OTel GenAI + OpenInference），完成 v2 Commit (`313c2bc`) | Schema 结构审查 | ✅ |
| 03 | 标准化适配器 | 实现 `tracefold/adapters/base.py`、`codex.py`、`claude_code.py`、`hy_generic.py` 与自动格式嗅探注册表 | 本机 3 条真实 Trace 实测 | ✅ |
| 04 | 语义聚合引擎 | 实现 `aggregator/hierarchy.py`（10x 指数层级判别与基线聚合）与 `semantic_merge.py`（Overlay 合并与约束校验） | 单元测试验证 | ✅ |
| 05 | 前端静态模板 | 借鉴 Langfuse / Arize Phoenix 设计语言，编写自包含单文件 `template/trace_viewer.html` 与 `scripts/build_report.py` | 静态构建验证 | ✅ |
| 06 | 复合命令拆解升级 | 通过实测真实 Codex 日志发现 JS-repl `tools.exec_command`/`write_stdin`/`apply_patch` 包装，升级 `tracefold/adapters/base.py` 实现真实 1→N 原子拆解，搭建无头 Chromium 截图脚本 `dev/capture_screenshots.py` 并首帧读图 | 5 项单测 + `iter06_baseline` 读图 | ✅ |
| 07 | 真实语义分析 (故障) | 深度解析本机真实 Codex 987 行简历编译故障会话，编写 `examples/overlays/build_pdf_fault.json`（含中途 22 轮用户交互建模） | 约束校验 | ✅ |
| 08 | 真实语义分析 (性能) | 深度解析本机真实 Codex 1206 行 *CPElide* 多芯片 GPU 论文实验复现会话（将 80+ 轮询噪声聚合为清晰瓶颈阶段）与 Claude Code/Multica 真实会话 | 约束校验 | ✅ |
| 09 | 思维导图重心布局 | 重构三栏垂直布局为 `layoutMindmapColumns()` 子节点重心对齐算法，彻底消除 L1→L2→L3 连线交叉与面条图 | 视觉对比检查 | ✅ |
| 10 | 耗时编码与聚焦模式 | 优化非线性有界高度（严格 1×–3×）与纯红透明度热力条，新增「聚焦分支」模式与 URL Hash 深链状态支持 | 6 视图自动截图验证 | ✅ |
| 11 | Skill 文档沉淀 | 编写精简不过拟合的 3 段式 `SKILL.md`，产出 6 视图截图套件并启动独立 `Code & UX Auditor` Sub-agent 深度审计 | 6 视图读图 + Sub-agent 审计 | ✅ |
| 12 | 适配器输出与耗时修复 | 修复 Codex `input_text` 数组解包，修复 Claude Code 推理延迟归属（避免归入 User Span） | 真实数据复测 | ✅ |
| 13 | 1→N 拆解实证与短标题 | 在 `build_pdf_fault.json` 中对真实复合命令 `sp_0007` 实施 `#op0/#op1/#op2` 跨意图拆解，收紧超长标题 | 构建零告警验证 | ✅ |
| 14 | 4 级窗口与快捷键 | 为 depth=4 超长 Trace 新增 `L1–L3 / L2–L4` 窗口切换、卡片 `1→N` 徽标与 `Esc`/`1`/`2`/`3` 快捷键 | 交互与截图验证 (`iter14`) | ✅ |
| 15 | 审计 P0 修复 (后端) | 修复 Codex JSON `exit_code` 非零报错漏检、改用括号配平扫描器修复 JS-repl 嵌套 `{}` 截断与 `apply_patch` 重复、新增递归 `truncate_value`、补齐 OTel/Claude Token 提取 | 单测验证 | ✅ |
| 16 | 审计 P0/P1 修复 (校验与 Skill) | 统一标题硬上限为 20 字；基线聚合纳管 `reasoning`/`system`；校验器拦截孤儿节点与未知 `span_refs`；`build_report.py` 严格解析相对路径并禁止静默回退；Skill 补充两阶段流程与最小 JSON 模板 | 单测与构建校验 | ✅ |
| 17 | 审计 P0/P1/P2 修复 (前端) | 修复窗口缩放后展开卡片重叠；切 Trace 重置状态；Raw View 补齐 `output` 搜索、`Wait` 过滤、Turn 分割线、语义节点反向跳转、空态提示与 `↑/↓` 键导航；补齐顶部 Cost 显示、时间轴视口指示条、L1 `#1` 序号徽标、路径不破词与侧栏加宽 | 7 视图截图验证 (`iter18`) | ✅ |
| 18 | 测试矩阵扩容 | 扩充 `tests/test_pipeline.py` 至 7 组深度用例（含 1200 Span 自动 4 级聚合压力测试、嵌套括号、exit_code 报错、孤儿/超长/未知 ref 拦截） | `unittest` 7/7 全绿 | ✅ |
| 19 | 窄屏响应式精修 | 基于 `1180x820` 窄屏截图发现 L1 标题挤压问题，补充 `@media (max-width: 1280px)` 紧凑栏宽与徽标排版，清理冗余 `demo_report.html` | 窄屏 + 桌面双尺寸复拍 | ✅ |
| 20 | 文档同步与自检 | 同步更新 `docs/DESIGN.md`（确认所有公式、功能与「自主决策与待确认项」与最终代码 100% 一致） | 文档代码交叉核对 | ✅ |
| 21 | 终审回归验收 | 全量单测 + 零警告重新生成 `examples/report.html` + 终版多视图截图复查 + Git 工作树洁净提交 | 最终全量验收 | ✅ |
| 22 | 服务化与 Trace 管理 | 增加 23333 服务、`.trace/TRACE_*` 存储与安全导入器，迁移 operator issue traces 并保留 raw/derived 分层，补充根目录 README/Skill，Raw View 展示紧凑原子子行并修复展开跳顶 | 服务 API、导入清单、JS 语法检查、unittest 7/7 | ✅ |
