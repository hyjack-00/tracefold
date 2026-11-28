# Changelog

All notable changes to TraceFold are documented here.

## [0.1.0] - 2026-11-28

Initial public release.

### Added

- Multi-harness trace normalization for Codex, Claude Code, HY/OpenInference, and generic JSONL.
- Three-level semantic canvas: Phases (L1) → Tasks (L2) → Intents (L3) → Raw Trace.
- Lossless raw tool calls with atomic command decomposition (`atomic_ops`).
- Semantic overlay validation, quality checker, and `--strict` build gate.
- Analyzer provenance (`model` for the original trace, `analyzer` for the clustering agent).
- Lazy viewer: inventory first, then `semantic`, `raw`, and tool payloads on demand.
- Optional offline snapshot mode (`--snapshot`) with gzip, ETag, and per-trace payloads.
- Bilingual documentation: `README.md` / `README.zh-CN.md` and `SKILL.md` / `SKILL.zh-CN.md`.

### Changed

- Rebranded from Agent Trace Viz to **TraceFold**.
- Core library moved to the top-level `tracefold/` package.
- Replaced filled auto-baseline text with an empty skeleton (structure/timing/refs only).

### Security

- Hardened archive import and `store:` path resolution against path traversal.
