# Agent Trace Viz

Agent Trace Viz turns long Agent sessions into a compact semantic trace view while keeping the received source data available for inspection. The repository contains the reusable [AGENT_TRACE_SKILL.md](AGENT_TRACE_SKILL.md), adapters, aggregation helpers, and a browser viewer.

## Start the service

```bash
python3 server.py
```

Open `http://localhost:23333`. The service serves the bundled example report and exposes `GET /api/traces` for the trace inventory.

## Import a trace archive

```bash
python3 scripts/import_trace_bundle.py /path/to/traces.zip
```

Imports live in `.trace/TRACE_*`. Each trace folder keeps `raw/` unchanged and reserves `normalized/` and `aggregated/` for derived artifacts. Trace folders are identified by the `TRACE_` prefix and are ignored by Git.

## Build a report

```bash
python3 scripts/build_report.py --config examples/manifest.json --out-html examples/report.html
```

The design and development records are in [`dev/`](dev/), while the reusable workflow is in [`AGENT_TRACE_SKILL.md`](AGENT_TRACE_SKILL.md).
