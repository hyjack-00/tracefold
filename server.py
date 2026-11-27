#!/usr/bin/env python3
"""Agent Trace Viz local HTTP service (port 2333).

Scans `.trace/` for `TRACE_*` bundles (both at root and inside single-level
category folders), serves the unified canvas viewer, and exposes:
  - GET /api/traces            -> inventory (grouped folders + root traces + bundled examples)
  - GET /api/trace?id=<rel>    -> load a specific trace bundle (or return structured parse error)
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adapters import load_trace
from aggregator import apply_semantic_overlay, build_baseline_hierarchy

STORE = ROOT / ".trace"
EXAMPLES_BUNDLE = ROOT / "examples" / "bundle.json"
VIEWER_TEMPLATE = ROOT / "template" / "trace_viewer.html"


def _inspect_trace_dir(trace_dir: Path, group: Optional[str] = None) -> Dict[str, Any]:
    rel = str(trace_dir.relative_to(STORE))
    item: Dict[str, Any] = {
        "id": f"store:{rel}",
        "name": trace_dir.name,
        "title": trace_dir.name.removeprefix("TRACE_"),
        "group": group,
        "source": "store",
        "path": str(trace_dir.relative_to(ROOT)),
        "harness": "unknown",
        "scenario": "general",
        "status": "ok",
    }
    manifest = trace_dir / "manifest.json"
    if manifest.exists():
        try:
            m = json.loads(manifest.read_text(encoding="utf-8"))
            if isinstance(m, dict):
                item["title"] = m.get("title") or m.get("name") or item["title"]
                item["harness"] = m.get("harness") or item["harness"]
                item["scenario"] = m.get("scenario") or item["scenario"]
                item["subtitle"] = m.get("subtitle") or m.get("description") or ""
        except Exception as exc:
            item["status"] = "error"
            item["error"] = f"manifest.json 解析失败: {exc}"
    return item


def scan_inventory() -> Dict[str, Any]:
    """Return single-level grouped folders, root traces, and bundled example traces."""
    root_traces: List[Dict[str, Any]] = []
    folders: List[Dict[str, Any]] = []

    if STORE.exists():
        for entry in sorted(STORE.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            if entry.name.startswith("TRACE_"):
                root_traces.append(_inspect_trace_dir(entry, group=None))
            else:
                # Single-level category folder: recursively collect TRACE_* inside it
                children: List[Dict[str, Any]] = []
                for sub in sorted(entry.rglob("TRACE_*")):
                    if sub.is_dir():
                        children.append(_inspect_trace_dir(sub, group=entry.name))
                if children:
                    folders.append({"name": entry.name, "traces": children})

    example_traces: List[Dict[str, Any]] = []
    if EXAMPLES_BUNDLE.exists():
        try:
            bundle = json.loads(EXAMPLES_BUNDLE.read_text(encoding="utf-8"))
            for idx, doc in enumerate(bundle.get("traces") or []):
                m = doc.get("meta") or {}
                example_traces.append({
                    "id": f"example:{idx}",
                    "name": m.get("trace_id") or f"example_{idx}",
                    "title": m.get("title") or f"Example {idx + 1}",
                    "subtitle": m.get("subtitle") or "",
                    "group": "examples",
                    "source": "example",
                    "harness": m.get("harness") or "generic",
                    "scenario": m.get("scenario") or "general",
                    "span_count": len(doc.get("spans") or []),
                    "duration_ms": m.get("duration_ms") or 0,
                    "status": "ok",
                })
        except Exception:
            pass

    return {
        "root_traces": root_traces,
        "folders": folders,
        "examples": example_traces,
    }


def load_trace_by_id(trace_id: str) -> Dict[str, Any]:
    """Load a single AgentTraceDocument by ID, or raise a descriptive ValueError."""
    if trace_id.startswith("example:"):
        idx = int(trace_id.split(":", 1)[1])
        bundle = json.loads(EXAMPLES_BUNDLE.read_text(encoding="utf-8"))
        traces = bundle.get("traces") or []
        if 0 <= idx < len(traces):
            return traces[idx]
        raise ValueError(f"示例索引越界: {idx}")

    if not trace_id.startswith("store:"):
        raise ValueError(f"未知的 Trace ID 格式: {trace_id}")

    rel = trace_id.split(":", 1)[1]
    target = (STORE / rel).resolve()
    if not str(target).startswith(str(STORE.resolve())) or not target.is_dir():
        raise ValueError(f"Trace 目录不存在或路径非法: {rel}")

    # 1. Prefer pre-aggregated unified JSON in aggregated/
    agg_dir = target / "aggregated"
    if agg_dir.is_dir():
        for jf in sorted(agg_dir.glob("*.json")):
            data = json.loads(jf.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "meta" in data and "spans" in data:
                return data
            if isinstance(data, dict) and "traces" in data and data["traces"]:
                return data["traces"][0]

    # 2. Try normalized/ + optional overlay
    norm_dir = target / "normalized"
    if norm_dir.is_dir():
        for jf in sorted(norm_dir.glob("*.json")):
            data = json.loads(jf.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "meta" in data and "spans" in data:
                if not (data.get("hierarchy") or {}).get("nodes"):
                    data["hierarchy"] = build_baseline_hierarchy(data)
                return data

    # 3. Fallback: try parsing a raw .jsonl trace inside raw/
    raw_dir = target / "raw"
    if raw_dir.is_dir():
        jsonl_files = sorted(raw_dir.rglob("*.jsonl"))
        if jsonl_files:
            doc = load_trace(str(jsonl_files[0]), title=target.name.removeprefix("TRACE_"))
            if doc.get("spans"):
                doc["hierarchy"] = build_baseline_hierarchy(doc)
                return doc

    # Could not parse any valid trace -> return explicit diagnostic error
    contents = [str(p.relative_to(target)) for p in sorted(target.rglob("*"))[:12]]
    raise ValueError(
        f"无法从 `{rel}` 解析出标准 Trace 文档。\n"
        f"• aggregated/ 中未找到已聚合的 AgentTraceDocument JSON\n"
        f"• normalized/ 中未找到标准化 Trace JSON\n"
        f"• raw/ 中未找到可直接解析的 .jsonl 会话日志\n\n"
        f"目录内容预览:\n  - " + "\n  - ".join(contents or ["(空目录)"])
    )


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory=None, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _send_json(self, code: int, obj: Any) -> None:
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/traces":
            self._send_json(200, scan_inventory())
            return
        if parsed.path == "/api/trace":
            qs = parse_qs(parsed.query)
            tid = (qs.get("id") or [""])[0]
            try:
                doc = load_trace_by_id(tid)
                self._send_json(200, {"ok": True, "trace": doc})
            except Exception as exc:
                self._send_json(200, {"ok": False, "id": tid, "error": str(exc)})
            return
        if parsed.path in ("/", "/index.html"):
            html = VIEWER_TEMPLATE.read_text(encoding="utf-8")
            # Live service mode: empty embedded bundle signals frontend to load from /api/traces
            html = html.replace("__TRACE_DATA_JSON__", json.dumps({"mode": "service", "traces": []}))
            payload = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        super().do_GET()


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve Agent Trace Viz on port 23333.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=23333)
    args = parser.parse_args()
    STORE.mkdir(exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Agent Trace Viz service listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
