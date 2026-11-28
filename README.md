# TraceFold

[English](README.md) | [简体中文](README.zh-CN.md)

**TraceFold** turns long, noisy Agent execution traces into a multi-level semantic narrative canvas (`Phases L1 → Tasks L2 → Intents L3 → Raw Trace`) while preserving full raw tool calls, atomic command decomposition, and inspectable evidence.

> **Language tip for Agents:** This repository ships both an English skill ([`SKILL.md`](SKILL.md)) and a Chinese skill ([`SKILL.zh-CN.md`](SKILL.zh-CN.md)). **If your target trace is in Chinese, use [`SKILL.zh-CN.md`](SKILL.zh-CN.md)** so the clustering agent follows the Chinese phrasing and reference expressions directly.

> Requires Python 3.10+ (standard library only).

**Version:** [0.1.0](CHANGELOG.md)

---

## Quick Start (Port 23333)

```bash
python3 server.py --port 23333
```

Open `http://localhost:23333` (binds `0.0.0.0:23333` for remote access). The service uses only the Python standard library, scans `.trace/` on demand, and loads traces in layers (`semantic` → `raw` → `tools`).

![TraceFold canvas showing the CPElide experiment-reproduction trace](assets/tracefold-quickstart.png)

### Optional Offline Snapshot Mode

```bash
python3 server.py --snapshot --port 23333
```

Generates a self-contained `report.html` embedding all discovered traces and automatically rebuilds when `.trace/` changes.

---

## Repository Structure

```text
agent_trace_viz/
├── SKILL.md                   # English Agent Skill (semantic clustering workflow)
├── SKILL.zh-CN.md             # Chinese Agent Skill (use for Chinese traces)
├── server.py                  # Root entrypoint launching tracefold/server.py
├── tracefold/                  # Core library & HTTP service
│   ├── adapters/              # Multi-harness normalizers (Codex, Claude Code, Generic)
│   ├── aggregator/            # Hierarchy merger, validator & quality checks
│   └── server.py              # Layered on-demand HTTP service
├── scripts/                   # Agent-callable CLI tools
│   ├── build_report.py        # Normalize / merge overlay / render static HTML
│   ├── check_semantic_quality.py
│   └── import_trace_bundle.py # Import raw archives into .trace/TRACE_*
├── schemas/trace_schema.json  # Unified AgentTraceDocument schema (OTel/OpenInference-aligned)
├── template/trace_viewer.html # Zero-build unified horizontal canvas frontend
├── examples/                  # Curated examples + raw Codex sessions under examples/raw/
├── assets/                    # README screenshots
├── tests/                     # Unit & integration test suite
└── dev/                       # Development docs, iteration logs & screenshots
```

---

## Trace Storage Convention (`.trace/`)

- `.trace/` is gitignored so the repository stays data-independent.
- Any folder prefixed with **`TRACE_`** is treated as a self-contained trace bundle (`raw/`, `normalized/`, `aggregated/trace.json`, `manifest.json`).
- Top-level `TRACE_*` folders appear flat in the sidebar; non-`TRACE_` top-level folders act as collapsible groups.
- If a trace bundle cannot be parsed, the UI surfaces a clear diagnostic error panel instead of failing silently.

```bash
# Import a raw archive into .trace/TRACE_*
python3 scripts/import_trace_bundle.py /path/to/traces.zip

# Build a standalone static HTML report
python3 scripts/build_report.py --config examples/manifest.json --out-html examples/report.html
```
