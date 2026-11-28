---
name: tracefold
description: Standardize Agent traces, perform multi-level semantic clustering into overlay.json, and store/serve them in TraceFold.
---

# TraceFold — Semantic Trace Clustering & Visualization

> **Note:** For Chinese traces, use [`SKILL.zh-CN.md`](SKILL.zh-CN.md) so the clustering agent applies Chinese phrasing and reference expressions directly.

## Workflow

1. **Normalize**: Convert raw harness logs into a unified `AgentTraceDocument` under `.trace/TRACE_<name>/raw/` and `normalized/`.
2. **Semantic Clustering**: Read the normalized spans, author `overlay.json`, merge via `scripts/build_report.py --strict` into `aggregated/trace.json`, and pass `scripts/check_semantic_quality.py` (exit code `0`).
3. **Serve**: Run `python3 server.py --port 23333` to explore traces in the unified horizontal canvas.

---

## 1. Trace Normalization

- **Built-in adapters**: Codex (`src/tracefold/adapters/codex.py`) and Claude Code (`src/tracefold/adapters/claude_code.py`). Other harnesses can be converted to `schemas/trace_schema.json` or added to `src/tracefold/adapters/hy_generic.py`.
- **Lossless preservation & atomic decomposition**: Never delete raw tool calls. Compound shell/JS calls are decomposed into `atomic_ops[]` on the parent span (`sp_xxxx#opN`) for compact multi-line display and optional fine-grained referencing.
- **Normalize command**:
  ```bash
  python3 scripts/build_report.py --trace <raw.jsonl> \
    --out-json .trace/TRACE_demo/normalized/trace.json --out-html /tmp/preview.html
  ```

---

## 2. Multi-Level Semantic Clustering

### 2.1 Three-Level Semantic Hierarchy

TraceFold uses a bottom-up abstraction tree **`Phases (L1) → Tasks (L2) → Intents (L3) → Raw Trace`**:

- **L1 (Phase)**: High-level milestones answering *"What major phases made up this session?"* (rendered with title + 2-line preview).
- **L2 (Task)**: Concrete sub-tasks within each phase.
- **L3 (Intent)**: Finest semantic units merging consecutive exploration, polling, or edits toward a single goal, mapped directly onto contiguous raw span ranges.
- **Very long sessions**: Default is 3 semantic levels; extend to 4 levels if a trace spans thousands of turns.

### 2.2 Scope & Scenarios

- **One trace, one coherent story**: If an excerpt mixes multiple issues, declare the primary scope in `title`/`subtitle` and note exclusions.
- **Scenario lenses**: Choose the closest narrative arc (`fault_reproduction`, `debugging`, `performance_optimization`, `feature_implementation`, `refactoring_migration`, `environment_setup`, `research_reproduction`, `code_review_audit`, `data_analysis`, `ui_iteration`, or `general`).
- **Intent `category` (soft reference)**: `explore`, `plan`, `edit`, `execute`, `profile`, `verify`, `debug`, `user_input`, `wait`, `synthesize`.

### 2.3 Reference Scale (No Hard Caps)

Follow natural semantic boundaries rather than rigid limits:

- **Medium session (~200 raw spans)**: Roughly **3–6 L1 Phases**, **10–20 L2 Tasks**, **20–60 L3 Intents**.
- **Shorter session (~60–80 raw spans)**: Roughly **2–3 L1 Phases**, **4–6 L2 Tasks**, **10–20 L3 Intents**.
- **Rule of thumb**: Aim for **2–4 children per parent**; ~8–12 raw spans typically form one L3 Intent.
- **User interventions**: Preserve mid-trace user messages as `actor: "user"` in L3 and mark parent phases as `actor: "mixed"`.
- **Fresh-context subagent**: For long traces, spawn an independent fresh-context subagent to cluster from the normalized span digest.

### 2.4 Node Quality Standards

Every node should answer four questions: **Target** (repo/file/symbol/command), **Evidence** (exit code/log/metric/diff), **Judgment** (what was confirmed or ruled out), and **Outcome** (change + verification status).

- **`title`**: Concise `action + target` (never truncated with `…`, never prefixed with `"Phase 1"` or `"Step 1"` — the UI renders `#1`).
- **`summary`**: 1–3 complete sentences containing concrete facts.
- **`bullets[]`**: Evidence chain (key commands, errors, diffs, metrics).
- **`outcome`**: Concrete conclusion and verification status.

### 2.5 Build & Quality Gate

```bash
python3 scripts/build_report.py --trace <raw.jsonl> --overlay overlay.json \
  --scenario fault_reproduction --strict \
  --out-json .trace/TRACE_demo/aggregated/trace.json --out-html /tmp/preview.html

python3 scripts/check_semantic_quality.py .trace/TRACE_demo/aggregated/trace.json
```

---

## 3. Storage & Service

- Store traces in `.trace/TRACE_<name>/` (`raw/`, `normalized/`, `aggregated/trace.json`, `manifest.json`). Non-`TRACE_` top-level folders under `.trace/` appear as collapsible sidebar groups.
- Start the layered on-demand server on port **23333**:
  ```bash
  python3 server.py --port 23333
  ```
