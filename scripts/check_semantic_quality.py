#!/usr/bin/env python3
"""Check whether aggregated traces carry real semantics instead of baseline filler.

Examples:
    python3 scripts/check_semantic_quality.py .trace/TRACE_demo/aggregated/trace.json
    python3 scripts/check_semantic_quality.py --store .trace
    python3 scripts/check_semantic_quality.py --store .trace --json

Exit code is 1 when any trace is `baseline` or `weak` (unless --warn-only).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tracefold.aggregator.quality import check_semantic_quality


def _iter_docs(path: Path) -> Iterator[Tuple[str, Dict[str, Any]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("traces"), list):
        for idx, doc in enumerate(data["traces"]):
            if isinstance(doc, dict) and "meta" in doc and "spans" in doc:
                yield f"{path}#{idx}", doc
        return
    if isinstance(data, dict) and "meta" in data and "spans" in data:
        yield str(path), data


def main() -> None:
    parser = argparse.ArgumentParser(description="Check semantic quality of trace hierarchies.")
    parser.add_argument("paths", nargs="*", help="aggregated trace JSON files or bundles")
    parser.add_argument("--store", type=Path, help="scan <store>/**/aggregated/*.json")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--warn-only", action="store_true", help="always exit 0")
    parser.add_argument("--show", type=int, default=6, help="max issues shown per trace")
    args = parser.parse_args()

    files: List[Path] = [Path(p) for p in args.paths]
    if args.store:
        files.extend(sorted(args.store.rglob("aggregated/*.json")))
    if not files:
        parser.error("Provide one or more JSON paths or --store .trace")

    reports: List[Dict[str, Any]] = []
    failed = 0
    for path in files:
        if not path.is_file():
            print(f"[MISS] {path}", file=sys.stderr)
            failed += 1
            continue
        docs = list(_iter_docs(path))
        if not docs:
            print(f"[SKIP] {path} (not an AgentTraceDocument)", file=sys.stderr)
            continue
        for label, doc in docs:
            result = check_semantic_quality(doc)
            title = (doc.get("meta") or {}).get("title") or "?"
            report = {
                "target": label,
                "title": title,
                "verdict": result["verdict"],
                "provenance": result["provenance"],
                "errors": result["errors"],
                "warnings": result["warnings"],
                "stats": result["stats"],
            }
            reports.append(report)
            if result["verdict"] != "semantic":
                failed += 1

    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    else:
        for report in reports:
            verdict = report["verdict"]
            marker = {"semantic": "OK  ", "weak": "WARN", "baseline": "FAIL"}.get(verdict, "????")
            print(
                f"[{marker}] {report['target']} :: {report['title']} "
                f"(errors={len(report['errors'])}, warnings={len(report['warnings'])}, "
                f"bad_nodes={report['stats']['bad_node_count']}/{report['stats']['node_count']})"
            )
            for issue in (report["errors"] + report["warnings"])[: max(0, args.show)]:
                print(f"       - {issue}")
        print(f"\n{len(reports)} trace(s) checked, {failed} not semantic.", file=sys.stderr)

    if failed and not args.warn_only:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
