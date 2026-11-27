#!/usr/bin/env python3
"""Agent Trace Viz local HTTP service (port 23333).

Default mode is **lazy**:

- the shell page loads the trace inventory only;
- clicking a trace fetches ``layer=semantic`` (meta + hierarchy) first;
- ``layer=raw`` (lightweight spans) is fetched in the background;
- tool input/output/atomic ops are a separate ``layer=tools`` package, requested
  only when the user opens the T (tool) filter.

``--snapshot`` is an optional offline mode that embeds every trace in a
self-contained ``report.html`` (split per-trace payloads), with a background
watcher and ``POST /api/refresh``.

API:
  - GET  /api/traces                          -> inventory
  - GET  /api/trace?id=<id>&layer=semantic|raw|tools|full
  - GET  /api/snapshot                        -> snapshot metadata (snapshot mode)
  - POST /api/refresh                         -> rebuild snapshot (snapshot mode)
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import html as html_lib
import json
import os
import sys
import threading
import traceback
from datetime import datetime, timezone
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
SNAPSHOT_HTML = ROOT / "report.html"


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _inspect_trace_dir(
    trace_dir: Path,
    group: Optional[str] = None,
    store_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    store = store_dir or STORE
    rel = str(trace_dir.relative_to(store))
    item: Dict[str, Any] = {
        "id": f"store:{rel}",
        "name": trace_dir.name,
        "title": trace_dir.name.removeprefix("TRACE_"),
        "group": group,
        "source": "store",
        "path": _display_path(trace_dir),
        "harness": "unknown",
        "model": "",
        "analyzer": None,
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
                item["model"] = m.get("model") or item["model"]
                item["analyzer"] = m.get("analyzer") or item["analyzer"]
                item["scenario"] = m.get("scenario") or item["scenario"]
                item["subtitle"] = m.get("subtitle") or m.get("description") or ""
                if m.get("span_count"):
                    item["span_count"] = m["span_count"]
                if m.get("duration_ms"):
                    item["duration_ms"] = m["duration_ms"]
        except Exception as exc:
            item["status"] = "error"
            item["error"] = f"manifest.json 解析失败: {exc}"
    return item


def scan_inventory(
    store_dir: Optional[Path] = None,
    examples_bundle: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return single-level grouped folders, root traces, and bundled example traces."""
    store = Path(store_dir or STORE)
    examples_path = Path(examples_bundle or EXAMPLES_BUNDLE)
    root_traces: List[Dict[str, Any]] = []
    folders: List[Dict[str, Any]] = []

    if store.exists():
        for entry in sorted(store.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            if entry.name.startswith("TRACE_"):
                root_traces.append(_inspect_trace_dir(entry, group=None, store_dir=store))
            else:
                # Single-level category folder: recursively collect TRACE_* inside it
                children: List[Dict[str, Any]] = []
                for sub in sorted(entry.rglob("TRACE_*")):
                    if sub.is_dir():
                        children.append(_inspect_trace_dir(sub, group=entry.name, store_dir=store))
                if children:
                    folders.append({"name": entry.name, "traces": children})

    example_traces: List[Dict[str, Any]] = []
    if examples_path.exists():
        try:
            bundle = json.loads(examples_path.read_text(encoding="utf-8"))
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
                    "model": m.get("model") or "",
                    "analyzer": m.get("analyzer") or None,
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


def load_trace_by_id(
    trace_id: str,
    store_dir: Optional[Path] = None,
    examples_bundle: Optional[Path] = None,
) -> Dict[str, Any]:
    """Load a single AgentTraceDocument by ID, or raise a descriptive ValueError."""
    store = Path(store_dir or STORE)
    examples_path = Path(examples_bundle or EXAMPLES_BUNDLE)

    if trace_id.startswith("example:"):
        idx = int(trace_id.split(":", 1)[1])
        bundle = json.loads(examples_path.read_text(encoding="utf-8"))
        traces = bundle.get("traces") or []
        if 0 <= idx < len(traces):
            return traces[idx]
        raise ValueError(f"示例索引越界: {idx}")

    if not trace_id.startswith("store:"):
        raise ValueError(f"未知的 Trace ID 格式: {trace_id}")

    rel = trace_id.split(":", 1)[1]
    target = (store / rel).resolve()
    if not str(target).startswith(str(store.resolve())) or not target.is_dir():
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


SPAN_BASE_FIELDS = (
    "span_id",
    "parent_span_id",
    "seq",
    "turn_index",
    "kind",
    "openinference_kind",
    "name",
    "started_at",
    "ended_at",
    "duration_ms",
    "offset_ms",
    "status",
    "summary",
)


def _base_span(span: Dict[str, Any]) -> Dict[str, Any]:
    item = {k: span.get(k) for k in SPAN_BASE_FIELDS}
    # Tool payloads (command/output/atomic ops) are a separate package. User
    # and assistant messages stay in the base raw layer so the inspector works
    # before the tool package is requested.
    if span.get("kind") != "tool":
        item["input"] = span.get("input")
        item["output"] = span.get("output")
    return item


def load_trace_layer(
    trace_id: str,
    layer: str = "full",
    store_dir: Optional[Path] = None,
    examples_bundle: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return one layer of a trace for on-demand loading.

    - semantic: meta + hierarchy (small, first paint)
    - raw: lightweight spans; tool calls are stubs
    - tools: tool input/output/atomic_ops keyed by span_id
    - full: the original AgentTraceDocument (API compatibility)
    """
    doc = load_trace_by_id(trace_id, store_dir=store_dir, examples_bundle=examples_bundle)
    if layer == "full":
        return doc
    spans = doc.get("spans") or []
    if layer == "semantic":
        return {
            "meta": doc.get("meta") or {},
            "hierarchy": doc.get("hierarchy") or {},
            "span_count": len(spans),
            "spans": [],
        }
    if layer == "raw":
        return {
            "span_count": len(spans),
            "spans": [_base_span(sp) for sp in spans],
        }
    if layer == "tools":
        tools: Dict[str, Any] = {}
        for sp in spans:
            if sp.get("kind") == "tool":
                tools[sp["span_id"]] = {
                    "input": sp.get("input"),
                    "output": sp.get("output"),
                    "atomic_ops": sp.get("atomic_ops") or [],
                }
        return {"tool_count": len(tools), "tools": tools}
    raise ValueError(f"未知的 layer: {layer}")


def _iter_inventory_items(inventory: Dict[str, Any]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    items.extend(inventory.get("root_traces") or [])
    for folder in inventory.get("folders") or []:
        items.extend(folder.get("traces") or [])
    items.extend(inventory.get("examples") or [])
    return items


def build_snapshot_bundle(
    store_dir: Optional[Path] = None,
    examples_bundle: Optional[Path] = None,
) -> Dict[str, Any]:
    """Embed every discoverable trace + inventory into one self-contained bundle."""
    store = Path(store_dir or STORE)
    examples_path = Path(examples_bundle or EXAMPLES_BUNDLE)
    inventory = scan_inventory(store_dir=store, examples_bundle=examples_path)

    traces: List[Dict[str, Any]] = []
    trace_index: Dict[str, int] = {}
    errors: Dict[str, str] = {}
    for item in _iter_inventory_items(inventory):
        tid = item["id"]
        try:
            doc = load_trace_by_id(tid, store_dir=store, examples_bundle=examples_path)
            if not (doc.get("hierarchy") or {}).get("nodes"):
                doc["hierarchy"] = build_baseline_hierarchy(doc)
        except Exception as exc:
            errors[tid] = str(exc)
            doc = {
                "meta": {
                    "trace_id": item.get("name") or tid,
                    "title": item.get("title") or item.get("name") or tid,
                    "subtitle": item.get("subtitle") or "",
                    "harness": item.get("harness") or "unknown",
                    "model": item.get("model") or "",
                    "scenario": item.get("scenario") or "general",
                },
                "spans": [],
                "hierarchy": {"depth": 0, "nodes": []},
            }
        if item.get("harness") and item["harness"] != "unknown":
            doc.setdefault("meta", {})["harness"] = item["harness"]
        if (doc.get("meta") or {}).get("title"):
            item["title"] = doc["meta"]["title"]
        if (doc.get("meta") or {}).get("subtitle"):
            item["subtitle"] = doc["meta"]["subtitle"]
        item["span_count"] = len(doc.get("spans") or [])
        if (doc.get("meta") or {}).get("analyzer"):
            item["analyzer"] = doc["meta"]["analyzer"]
        elif item.get("analyzer"):
            doc.setdefault("meta", {})["analyzer"] = item["analyzer"]
        if item.get("model"):
            doc.setdefault("meta", {})["model"] = item["model"]
        elif (doc.get("meta") or {}).get("model"):
            item["model"] = doc["meta"]["model"]
        trace_index[tid] = len(traces)
        traces.append(doc)

    return {
        "schema_version": "1.0.0",
        "mode": "embedded",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "inventory": inventory,
        "traces": traces,
        "trace_index": trace_index,
        "errors": errors,
    }


def render_snapshot_html(bundle: Dict[str, Any], template_path: Optional[Path] = None) -> str:
    template = Path(template_path or VIEWER_TEMPLATE)
    tpl = template.read_text(encoding="utf-8")

    # Split each trace into its own inert JSON <script> block. The main bundle
    # stays small (inventory + index), so first paint does not parse every trace.
    traces = bundle.get("traces") or []
    main = {k: v for k, v in bundle.items() if k != "traces"}
    main["payload_mode"] = "split"
    blocks: List[str] = []
    for tid, idx in (bundle.get("trace_index") or {}).items():
        if not isinstance(idx, int) or not (0 <= idx < len(traces)):
            continue
        doc_json = json.dumps(traces[idx], ensure_ascii=False).replace("</", "<\\/")
        attr = html_lib.escape(str(tid), quote=True)
        blocks.append(
            f'<script class="trace-payload" type="application/json" data-tid="{attr}">{doc_json}</script>'
        )

    payload = json.dumps(main, ensure_ascii=False).replace("</", "<\\/")
    return (
        tpl.replace("__TRACE_DATA_JSON__", payload)
        .replace("__TRACE_PAYLOADS__", "\n".join(blocks))
    )


def write_snapshot_html(html: str, output_html: Path) -> None:
    output_html.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_html.with_name(output_html.name + ".tmp")
    tmp.write_text(html, encoding="utf-8")
    os.replace(tmp, output_html)


def store_fingerprint(
    store_dir: Optional[Path] = None,
    examples_bundle: Optional[Path] = None,
    exclude: Optional[Path] = None,
) -> str:
    """Cheap content fingerprint used to detect new/changed traces."""
    store = Path(store_dir or STORE).resolve()
    examples_path = Path(examples_bundle or EXAMPLES_BUNDLE).resolve()
    exclude_path = Path(exclude).resolve() if exclude else None
    digest = hashlib.sha1()
    for base in (store, examples_path):
        if not base.exists():
            digest.update(b"missing\n")
            continue
        if base.is_file():
            if exclude_path and base == exclude_path:
                continue
            st = base.stat()
            digest.update(f"{base.name}|{st.st_size}|{st.st_mtime_ns}\n".encode())
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            if path.name.endswith(".tmp") or path.name.startswith(".~"):
                continue
            if exclude_path and path == exclude_path:
                continue
            st = path.stat()
            digest.update(
                f"{path.relative_to(base)}|{st.st_size}|{st.st_mtime_ns}\n".encode()
            )
    return digest.hexdigest()


class SnapshotStore:
    """Owns the generated snapshot HTML and keeps it fresh."""

    def __init__(
        self,
        output_html: Optional[Path] = None,
        store_dir: Optional[Path] = None,
        examples_bundle: Optional[Path] = None,
        template_path: Optional[Path] = None,
    ) -> None:
        self.output_html = Path(output_html or SNAPSHOT_HTML).resolve()
        self.store_dir = Path(store_dir or STORE).resolve()
        self.examples_bundle = Path(examples_bundle or EXAMPLES_BUNDLE).resolve()
        self.template_path = Path(template_path or VIEWER_TEMPLATE)
        self._lock = threading.Lock()
        self._fingerprint = ""
        self._stop = threading.Event()
        self._stats: Dict[str, Any] = {
            "generated_at": None,
            "trace_count": 0,
            "error_count": 0,
            "html_bytes": 0,
            "output": str(self.output_html),
        }

    @property
    def stats(self) -> Dict[str, Any]:
        return dict(self._stats)

    def fingerprint(self) -> str:
        return store_fingerprint(
            self.store_dir,
            self.examples_bundle,
            exclude=self.output_html,
        )

    def ensure(self, force: bool = False) -> Dict[str, Any]:
        fingerprint = self.fingerprint()
        with self._lock:
            if (
                not force
                and fingerprint == self._fingerprint
                and self.output_html.exists()
            ):
                return self.stats
            bundle = build_snapshot_bundle(self.store_dir, self.examples_bundle)
            html = render_snapshot_html(bundle, self.template_path)
            write_snapshot_html(html, self.output_html)
            self._fingerprint = fingerprint
            self._stats = {
                "generated_at": bundle["generated_at"],
                "trace_count": len(bundle["traces"]),
                "error_count": len(bundle["errors"]),
                "html_bytes": len(html.encode("utf-8")),
                "output": str(self.output_html),
            }
            return self.stats

    def watch(self, interval: float = 2.0) -> None:
        while not self._stop.wait(interval):
            try:
                before = self._fingerprint
                stats = self.ensure()
                if stats.get("generated_at") and self._fingerprint != before:
                    print(
                        f"[snapshot] updated: {stats['trace_count']} traces, "
                        f"{stats['html_bytes'] // 1024} KB -> {stats['output']}",
                        flush=True,
                    )
            except Exception:
                traceback.print_exc()

    def stop(self) -> None:
        self._stop.set()


class Handler(SimpleHTTPRequestHandler):
    snapshot_store: Optional[SnapshotStore] = None
    snapshot_mode = False

    def __init__(self, *args, directory=None, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _accepts_gzip(self) -> bool:
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    def _send_json(self, code: int, obj: Any) -> None:
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        body = payload
        encoding = None
        if len(payload) > 64 * 1024 and self._accepts_gzip():
            body = gzip.compress(payload, compresslevel=6, mtime=0)
            encoding = "gzip"
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Vary", "Accept-Encoding")
        if encoding:
            self.send_header("Content-Encoding", encoding)
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str) -> None:
        payload = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _serve_snapshot(self) -> None:
        store = self.snapshot_store
        if store is None:
            self.send_error(500, "Snapshot store is not configured")
            return
        try:
            store.ensure()
        except Exception as exc:
            traceback.print_exc()
            # Prefer serving a slightly stale snapshot over a hard failure.
            if not store.output_html.exists():
                self._send_json(500, {"ok": False, "error": f"快照生成失败: {exc}"})
                return
        payload = store.output_html.read_bytes()
        etag = '"' + hashlib.sha1(payload).hexdigest() + '"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Vary", "Accept-Encoding")
            self.end_headers()
            return

        body = payload
        encoding = None
        if self._accepts_gzip():
            body = gzip.compress(payload, compresslevel=6, mtime=0)
            encoding = "gzip"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("ETag", etag)
        self.send_header("Vary", "Accept-Encoding")
        if encoding:
            self.send_header("Content-Encoding", encoding)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/traces":
            self._send_json(200, scan_inventory())
            return
        if parsed.path == "/api/trace":
            qs = parse_qs(parsed.query)
            tid = (qs.get("id") or [""])[0]
            layer = (qs.get("layer") or ["full"])[0]
            try:
                data = load_trace_layer(tid, layer)
                if layer in ("raw", "tools"):
                    response = {"ok": True, "layer": layer, **data}
                else:
                    response = {"ok": True, "layer": layer, "trace": data}
                self._send_json(200, response)
            except Exception as exc:
                self._send_json(200, {"ok": False, "id": tid, "layer": layer, "error": str(exc)})
            return
        if parsed.path == "/api/snapshot":
            store = self.snapshot_store
            stats = store.stats if store else {}
            self._send_json(200, {"ok": bool(store), "mode": "snapshot" if store else "lazy", **stats})
            return
        if parsed.path in ("/", "/index.html"):
            if self.snapshot_mode:
                self._serve_snapshot()
            else:
                html = VIEWER_TEMPLATE.read_text(encoding="utf-8")
                # Lazy service mode: inventory + per-trace layers come from the API.
                html = html.replace(
                    "__TRACE_DATA_JSON__",
                    json.dumps({"mode": "service", "traces": []}),
                )
                html = html.replace("__TRACE_PAYLOADS__", "")
                self._send_html(html)
            return
        super().do_GET()

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/refresh":
            store = self.snapshot_store
            if store is None:
                self._send_json(500, {"ok": False, "error": "Snapshot store is not configured"})
                return
            try:
                stats = store.ensure(force=True)
                self._send_json(200, {"ok": True, **stats})
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": str(exc)})
            return
        self.send_error(404, "Not Found")


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve Agent Trace Viz on port 23333.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=23333)
    parser.add_argument(
        "--snapshot",
        action="store_true",
        help="Serve a prebuilt embedded snapshot instead of the default lazy API viewer.",
    )
    parser.add_argument(
        "--snapshot-out",
        default=str(SNAPSHOT_HTML),
        help="Path of the generated offline HTML snapshot (default: report.html).",
    )
    parser.add_argument(
        "--refresh-interval",
        type=float,
        default=2.0,
        help="Snapshot mode: seconds between .trace scans; 0 disables background refresh.",
    )
    args = parser.parse_args()

    STORE.mkdir(exist_ok=True)
    store: Optional[SnapshotStore] = None
    if args.snapshot:
        store = SnapshotStore(output_html=Path(args.snapshot_out).resolve())
        Handler.snapshot_store = store
        Handler.snapshot_mode = True
        stats = store.ensure(force=True)
        print(
            f"[snapshot] embedded {stats['trace_count']} trace(s), "
            f"{stats['html_bytes'] // 1024} KB -> {stats['output']}",
            flush=True,
        )
        if args.refresh_interval > 0:
            threading.Thread(
                target=store.watch,
                args=(args.refresh_interval,),
                daemon=True,
                name="snapshot-watcher",
            ).start()
            print(f"[snapshot] watching .trace/ every {args.refresh_interval:g}s", flush=True)
    else:
        Handler.snapshot_store = None
        Handler.snapshot_mode = False

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Agent Trace Viz service listening on http://{args.host}:{args.port}", flush=True)
    if args.snapshot:
        print("Embedded snapshot: GET /  |  Force refresh: POST /api/refresh", flush=True)
    else:
        print("Lazy mode: GET / (inventory + semantic/raw/tools layers)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if store is not None:
            store.stop()
        server.server_close()


if __name__ == "__main__":
    main()
