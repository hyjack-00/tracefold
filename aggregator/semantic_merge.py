"""Merge Agent-curated semantic annotations onto a normalized AgentTraceDocument."""
from __future__ import annotations

from typing import Any, Dict, List

from .hierarchy import validate_hierarchy


def apply_semantic_overlay(doc: Dict[str, Any], overlay: Dict[str, Any]) -> Dict[str, Any]:
    """Apply an Agent-curated semantic hierarchy overlay onto a raw trace document.

    Automatically resolves span_refs (supporting both `sp_0001` and `sp_0001#op0`),
    rolls up duration_ms / offset_ms / started_at / ended_at / children_ids bottom-up,
    and validates all 10x & fan-out constraints.
    """
    if overlay.get("title"):
        doc["meta"]["title"] = overlay["title"]
    if overlay.get("subtitle"):
        doc["meta"]["subtitle"] = overlay["subtitle"]
    if overlay.get("scenario"):
        doc["meta"]["scenario"] = overlay["scenario"]
    if overlay.get("harness"):
        doc["meta"]["harness"] = overlay["harness"]
    if overlay.get("model"):
        doc["meta"]["model"] = overlay["model"]
    if overlay.get("analyzer"):
        doc["meta"]["analyzer"] = overlay["analyzer"]

    span_map: Dict[str, Dict[str, Any]] = {}
    op_map: Dict[str, Dict[str, Any]] = {}
    for sp in doc.get("spans") or []:
        span_map[sp["span_id"]] = sp
        acc = sp.get("offset_ms", 0.0)
        for op in sp.get("atomic_ops") or []:
            op_map[op["op_id"]] = {
                "duration_ms": float(op.get("estimated_duration_ms", 0.0)),
                "offset_ms": acc,
                "started_at": sp.get("started_at"),
                "ended_at": sp.get("ended_at"),
                "status": sp.get("status", "ok"),
            }
            acc += float(op.get("estimated_duration_ms", 0.0))

    raw_nodes: List[Dict[str, Any]] = [dict(n) for n in (overlay.get("nodes") or [])]
    depth = int(overlay.get("depth", 3))
    level_labels = overlay.get("level_labels") or (
        ["总阶段 (L1)", "子阶段 (L2)", "任务组 (L3)", "意图 (L4)"]
        if depth == 4
        else ["阶段 (L1)", "任务 (L2)", "意图 (L3)"]
    )

    by_id: Dict[str, Dict[str, Any]] = {}
    for idx, n in enumerate(raw_nodes):
        n.setdefault("order", idx)
        n.setdefault("children_ids", [])
        n.setdefault("bullets", [])
        n.setdefault("outcome", "")
        n.setdefault("actor", "agent")
        n.setdefault("category", "execute")
        n.setdefault("status", "ok")
        n.setdefault("span_refs", [])
        n.setdefault("metrics", {})
        by_id[n["node_id"]] = n

    # Rebuild children_ids from parent_id deterministically
    for n in raw_nodes:
        n["children_ids"] = []
    for n in raw_nodes:
        pid = n.get("parent_id")
        if pid and pid in by_id:
            by_id[pid]["children_ids"].append(n["node_id"])

    # Compute timing bottom-up: leaf nodes from span_refs, parent nodes from children
    for lvl in range(depth, 0, -1):
        lvl_nodes = [n for n in raw_nodes if n["level"] == lvl]
        for order_i, n in enumerate(lvl_nodes):
            n["order"] = order_i
            if n["children_ids"]:
                children = [by_id[cid] for cid in n["children_ids"] if cid in by_id]
                if not n.get("duration_ms"):
                    n["duration_ms"] = round(sum(float(c.get("duration_ms", 0.0)) for c in children), 2)
                offsets = [float(c["offset_ms"]) for c in children if c.get("offset_ms") is not None]
                n["offset_ms"] = min(offsets) if offsets else 0.0
                starts = [c["started_at"] for c in children if c.get("started_at")]
                ends = [c["ended_at"] for c in children if c.get("ended_at")]
                n["started_at"] = min(starts) if starts else None
                n["ended_at"] = max(ends) if ends else None
                if not n["span_refs"]:
                    refs: List[str] = []
                    for c in children:
                        refs.extend(c.get("span_refs") or [])
                    # deduplicate preserving order
                    n["span_refs"] = list(dict.fromkeys(refs))
            else:
                refs = n.get("span_refs") or []
                durs: List[float] = []
                offs: List[float] = []
                starts: List[str] = []
                ends: List[str] = []
                for r in refs:
                    if r in op_map:
                        item = op_map[r]
                    elif r in span_map:
                        item = span_map[r]
                    else:
                        raise ValueError(f"Node {n['node_id']} references unknown span/op '{r}'")
                    durs.append(float(item.get("duration_ms", 0.0)))
                    offs.append(float(item.get("offset_ms", 0.0)))
                    if item.get("started_at"):
                        starts.append(item["started_at"])
                    if item.get("ended_at"):
                        ends.append(item["ended_at"])
                if not n.get("duration_ms"):
                    n["duration_ms"] = round(sum(durs), 2)
                n["offset_ms"] = min(offs) if offs else float(n.get("offset_ms", 0.0))
                n["started_at"] = min(starts) if starts else n.get("started_at")
                n["ended_at"] = max(ends) if ends else n.get("ended_at")

    doc["hierarchy"] = {
        "depth": depth,
        "level_labels": level_labels,
        "nodes": raw_nodes,
        "provenance": "semantic",
    }
    errors, _warnings = validate_hierarchy(doc)
    if errors:
        raise ValueError("Semantic overlay validation failed:\n" + "\n".join(errors))
    return doc
