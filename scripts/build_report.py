#!/usr/bin/env python3
"""Build a self-contained multi-trace semantic HTML visualization report."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
sys.path.insert(0, os.path.join(ROOT_DIR, "src"))

from tracefold.adapters import load_trace
from tracefold.aggregator import (
    apply_semantic_overlay,
    build_empty_skeleton,
    check_semantic_quality,
    validate_hierarchy,
)


def _resolve_path(path_str: str, base_dir: str | None) -> str:
    if os.path.isabs(path_str) or os.path.exists(path_str):
        return path_str
    if base_dir:
        cand = os.path.join(base_dir, path_str)
        if os.path.exists(cand):
            return cand
    repo_cand = os.path.join(ROOT_DIR, path_str)
    if os.path.exists(repo_cand):
        return repo_cand
    return path_str


def build_bundle(
    trace_specs: List[Dict[str, Any]],
    *,
    base_dir: str | None = None,
    strict: bool = False,
) -> Dict[str, Any]:
    traces: List[Dict[str, Any]] = []
    for spec in trace_specs:
        src = _resolve_path(spec["source"], base_dir)
        doc = load_trace(
            src,
            harness=spec.get("harness"),
            title=spec.get("title"),
            scenario=spec.get("scenario", "general"),
            max_output_chars=int(spec.get("max_output_chars", 6000)),
        )
        if spec.get("analyzer"):
            doc["meta"]["analyzer"] = spec["analyzer"]
        overlay_raw = spec.get("overlay")
        if overlay_raw:
            overlay_path = _resolve_path(overlay_raw, base_dir)
            if not os.path.isfile(overlay_path):
                raise FileNotFoundError(f"Overlay file not found: {overlay_raw} (resolved: {overlay_path})")
            with open(overlay_path, "r", encoding="utf-8") as fh:
                overlay = json.load(fh)
            doc = apply_semantic_overlay(doc, overlay)
        else:
            doc["hierarchy"] = build_empty_skeleton(doc)
        errors, warnings = validate_hierarchy(doc)
        if errors:
            raise ValueError(f"Validation failed for {src}:\n" + "\n".join(errors))
        if warnings:
            print(f"[WARN] {doc['meta']['title']}: {len(warnings)} title warnings (first: {warnings[0]})", file=sys.stderr)

        quality = check_semantic_quality(doc)
        if quality["verdict"] != "semantic":
            first = (quality["errors"] + quality["warnings"] or ["未知原因"])[0]
            print(
                f"[QUALITY:{quality['verdict']}] {doc['meta']['title']}: "
                f"{len(quality['errors'])} error(s), {len(quality['warnings'])} warning(s); "
                f"first: {first}",
                file=sys.stderr,
            )
            if strict:
                raise ValueError(
                    f"Semantic quality gate failed for {src} ({quality['verdict']}). "
                    "Write a real overlay and fix the issues above, or drop --strict."
                )
        traces.append(doc)

    return {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "traces": traces,
    }


def render_html(bundle: Dict[str, Any], template_path: str, output_html: str) -> None:
    with open(template_path, "r", encoding="utf-8") as fh:
        tpl = fh.read()
    # Escape closing </script> tags safely inside JSON payload
    payload = json.dumps(bundle, ensure_ascii=False).replace("</", "<\\/")
    html = tpl.replace("__TRACE_DATA_JSON__", payload).replace("__TRACE_PAYLOADS__", "")
    os.makedirs(os.path.dirname(os.path.abspath(output_html)), exist_ok=True)
    with open(output_html, "w", encoding="utf-8") as fh:
        fh.write(html)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build semantic Agent Trace visualization HTML.")
    parser.add_argument("--config", help="JSON manifest listing traces & optional semantic overlays.")
    parser.add_argument("--trace", action="append", help="Raw trace file path (can repeat).")
    parser.add_argument("--overlay", help="Optional semantic overlay JSON (when using single --trace).")
    parser.add_argument(
        "--scenario",
        default="general",
        choices=[
            "fault_reproduction",
            "debugging",
            "performance_optimization",
            "feature_implementation",
            "refactoring_migration",
            "environment_setup",
            "research_reproduction",
            "code_review_audit",
            "data_analysis",
            "ui_iteration",
            "general",
        ],
    )
    parser.add_argument("--template", default=os.path.join(ROOT_DIR, "template", "trace_viewer.html"))
    parser.add_argument("--analyzer-harness", help="Analyzer harness (e.g. agy, dsh).")
    parser.add_argument("--analyzer-model", help="Analyzer model (e.g. gemini-4-neon).")
    parser.add_argument("--analyzer-label", help="Human-readable analyzer label.")
    parser.add_argument("--out-html", required=True, help="Output HTML file path.")
    parser.add_argument("--out-json", help="Optional path to dump unified bundle JSON.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail when the hierarchy is an empty skeleton or has semantic-quality errors.",
    )
    args = parser.parse_args()

    specs: List[Dict[str, Any]] = []
    base_dir = None
    if args.config:
        base_dir = os.path.dirname(os.path.abspath(args.config))
        with open(args.config, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
            specs = cfg.get("traces", cfg) if isinstance(cfg, dict) else cfg
    elif args.trace:
        for i, p in enumerate(args.trace):
            specs.append({
                "source": p,
                "scenario": args.scenario,
                "overlay": args.overlay if i == 0 else None,
            })
    else:
        parser.error("Provide --config or at least one --trace.")

    analyzer = None
    if args.analyzer_harness or args.analyzer_model or args.analyzer_label:
        analyzer = {
            "harness": args.analyzer_harness or "",
            "model": args.analyzer_model or "",
            "label": args.analyzer_label or "",
        }
        for spec in specs:
            spec.setdefault("analyzer", analyzer)
    bundle = build_bundle(specs, base_dir=base_dir, strict=args.strict)
    if args.out_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
        with open(args.out_json, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh, ensure_ascii=False, indent=2)
    render_html(bundle, args.template, args.out_html)
    print(f"Generated {args.out_html} ({os.path.getsize(args.out_html) // 1024} KB) with {len(bundle['traces'])} trace(s).")


if __name__ == "__main__":
    main()
