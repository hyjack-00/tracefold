"""Multi-level semantic hierarchy builder (10x scale rule) and strict validator."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple


LEVEL_MAX_COUNTS = {1: 10, 2: 100, 3: 1000, 4: 10000}
MAX_CHILDREN_PER_PARENT = 20

_CAT_ZH = {
    "explore": "查看与定位",
    "plan": "分析与规划",
    "edit": "修改代码配置",
    "execute": "执行构建运行",
    "verify": "验证结果输出",
    "debug": "排查报错根因",
    "profile": "性能分析测量",
    "optimize": "性能压测调优",
    "user_input": "用户指令输入",
    "wait": "等待后台执行",
    "synthesize": "汇总结论回复",
}


def determine_depth(unit_count: int) -> int:
    """Deterministic 10x exponential rule: minimum 3 levels, 4 levels if > 1000 units."""
    if unit_count > 1000:
        return 4
    return 3


def _short_title(text: str, max_len: int = 15) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1] + "…"


def _chunk_items(items: List[Any], max_groups: int, max_per_group: int = MAX_CHILDREN_PER_PARENT) -> List[List[Any]]:
    """Split a chronological list into balanced contiguous groups respecting max_groups and max_per_group."""
    n = len(items)
    if n == 0:
        return []
    min_groups = math.ceil(n / max_per_group)
    target_groups = max(min_groups, min(max_groups, math.ceil(n / max(2, math.ceil(n / max_groups)))))
    target_groups = max(1, min(target_groups, n))
    base = n // target_groups
    rem = n % target_groups
    groups: List[List[Any]] = []
    idx = 0
    for g in range(target_groups):
        size = base + (1 if g < rem else 0)
        groups.append(items[idx : idx + size])
        idx += size
    return groups


def _extract_atomic_units(spans: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Flatten spans into chronological atomic units (splitting compound tool spans when heterogeneous)."""
    units: List[Dict[str, Any]] = []
    for sp in spans:
        kind = sp["kind"]
        if kind == "user":
            units.append({
                "ref": sp["span_id"],
                "actor": "user",
                "category": "user_input",
                "verb": "user",
                "target": "",
                "text": sp.get("summary") or str(sp.get("input") or "")[:80],
                "full": str(sp.get("input") or ""),
                "duration_ms": sp.get("duration_ms", 0.0),
                "offset_ms": sp.get("offset_ms", 0.0),
                "started_at": sp.get("started_at"),
                "ended_at": sp.get("ended_at"),
                "status": sp.get("status", "ok"),
                "turn_index": sp.get("turn_index", 0),
            })
        elif kind == "wait":
            units.append({
                "ref": sp["span_id"],
                "actor": "agent",
                "category": "wait",
                "verb": sp.get("name", "wait"),
                "target": "",
                "text": sp.get("summary") or "等待任务完成",
                "full": str(sp.get("output") or sp.get("input") or ""),
                "duration_ms": sp.get("duration_ms", 0.0),
                "offset_ms": sp.get("offset_ms", 0.0),
                "started_at": sp.get("started_at"),
                "ended_at": sp.get("ended_at"),
                "status": sp.get("status", "ok"),
                "turn_index": sp.get("turn_index", 0),
            })
        elif kind == "tool":
            ops = sp.get("atomic_ops") or []
            if len(ops) > 1:
                # 1-to-many split if atomic ops have distinct categories
                cats = {op.get("category") for op in ops}
                if len(cats) > 1:
                    acc_off = sp.get("offset_ms", 0.0)
                    for op in ops:
                        dur = float(op.get("estimated_duration_ms", 0.0))
                        units.append({
                            "ref": op["op_id"],
                            "actor": "agent",
                            "category": op.get("category", "execute"),
                            "verb": op.get("verb", sp["name"]),
                            "target": op.get("target", ""),
                            "text": f"{op.get('verb', '')} {op.get('target', '')}".strip() or op.get("command", "")[:60],
                            "full": op.get("command", ""),
                            "duration_ms": dur,
                            "offset_ms": acc_off,
                            "started_at": sp.get("started_at"),
                            "ended_at": sp.get("ended_at"),
                            "status": sp.get("status", "ok"),
                            "turn_index": sp.get("turn_index", 0),
                        })
                        acc_off += dur
                    continue
            first_op = ops[0] if ops else {}
            cat = "debug" if sp.get("status") == "error" else first_op.get("category", "execute")
            units.append({
                "ref": sp["span_id"],
                "actor": "agent",
                "category": cat,
                "verb": first_op.get("verb", sp["name"]),
                "target": first_op.get("target", ""),
                "text": sp.get("summary") or sp["name"],
                "full": first_op.get("command") or str(sp.get("input") or ""),
                "duration_ms": sp.get("duration_ms", 0.0),
                "offset_ms": sp.get("offset_ms", 0.0),
                "started_at": sp.get("started_at"),
                "ended_at": sp.get("ended_at"),
                "status": sp.get("status", "ok"),
                "turn_index": sp.get("turn_index", 0),
            })
        elif kind == "reasoning":
            units.append({
                "ref": sp["span_id"],
                "actor": "agent",
                "category": "plan",
                "verb": "think",
                "target": "",
                "text": sp.get("summary") or "内部推理分析",
                "full": str(sp.get("output") or ""),
                "duration_ms": sp.get("duration_ms", 0.0),
                "offset_ms": sp.get("offset_ms", 0.0),
                "started_at": sp.get("started_at"),
                "ended_at": sp.get("ended_at"),
                "status": sp.get("status", "ok"),
                "turn_index": sp.get("turn_index", 0),
            })
        elif kind == "system":
            units.append({
                "ref": sp["span_id"],
                "actor": "agent",
                "category": "debug" if sp.get("status") in ("error", "aborted") else "plan",
                "verb": sp.get("name", "system"),
                "target": "",
                "text": sp.get("summary") or sp.get("name", "系统事件"),
                "full": str(sp.get("input") or ""),
                "duration_ms": sp.get("duration_ms", 0.0),
                "offset_ms": sp.get("offset_ms", 0.0),
                "started_at": sp.get("started_at"),
                "ended_at": sp.get("ended_at"),
                "status": sp.get("status", "ok"),
                "turn_index": sp.get("turn_index", 0),
            })
        elif kind == "assistant":
            units.append({
                "ref": sp["span_id"],
                "actor": "agent",
                "category": "synthesize",
                "verb": "reply",
                "target": "",
                "text": sp.get("summary") or "阶段总结与回复",
                "full": str(sp.get("output") or ""),
                "duration_ms": sp.get("duration_ms", 0.0),
                "offset_ms": sp.get("offset_ms", 0.0),
                "started_at": sp.get("started_at"),
                "ended_at": sp.get("ended_at"),
                "status": sp.get("status", "ok"),
                "turn_index": sp.get("turn_index", 0),
            })
    return units


def _merge_consecutive_intents(units: List[Dict[str, Any]], max_group_size: int = 12) -> List[List[Dict[str, Any]]]:
    """Group adjacent units with same actor & category into leaf Intent clusters (~8-12 ops per intent)."""
    if not units:
        return []
    groups: List[List[Dict[str, Any]]] = []
    cur: List[Dict[str, Any]] = [units[0]]
    for u in units[1:]:
        prev = cur[-1]
        same_bucket = (
            u["actor"] == prev["actor"]
            and u["actor"] != "user"  # Keep user turns distinct!
            and u["category"] == prev["category"]
            and len(cur) < max_group_size
        )
        if same_bucket:
            cur.append(u)
        else:
            groups.append(cur)
            cur = [u]
    groups.append(cur)
    return groups


def _make_leaf_title(group: List[Dict[str, Any]]) -> str:
    first = group[0]
    if first["actor"] == "user":
        return _short_title("用户：" + first["text"], 14)
    cat = first["category"]
    target = next((u["target"] for u in group if u.get("target")), "")
    short_target = target.split("/")[-1][:10] if target else ""
    base = _CAT_ZH.get(cat, "执行操作")
    if short_target:
        return _short_title(f"{base[:2]} {short_target}", 14)
    return _short_title(base, 14)


def build_baseline_hierarchy(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Build a valid baseline 3-level (or 4-level) semantic hierarchy obeying 10x constraints."""
    spans = doc.get("spans") or []
    units = _extract_atomic_units(spans)
    depth = determine_depth(len(units))
    level_labels = (
        ["总阶段 (L1)", "子阶段 (L2)", "任务组 (L3)", "意图 (L4)"]
        if depth == 4
        else ["阶段 (L1)", "任务 (L2)", "意图 (L3)"]
    )

    if not units:
        return {"depth": depth, "level_labels": level_labels, "nodes": [], "provenance": "baseline"}

    # Target ~10 spans per leaf intent (capped by 10x rule) so 80-100 spans -> ~8-10 L3, 250 spans -> ~20-25 L3
    leaf_groups = _merge_consecutive_intents(units, max_group_size=12)
    target_leaves = max(3, min(LEVEL_MAX_COUNTS[depth], math.ceil(len(spans) / 10)))
    if len(leaf_groups) > target_leaves * 2:
        leaf_groups = _chunk_items(units, target_leaves, max_per_group=max(12, math.ceil(len(units) / target_leaves)))
    # Enforce leaf cap
    leaf_cap = LEVEL_MAX_COUNTS[depth]
    if len(leaf_groups) > leaf_cap:
        leaf_groups = _chunk_items(units, leaf_cap, max_per_group=max(6, math.ceil(len(units) / leaf_cap)))

    # Build leaf nodes (level = depth)
    leaf_nodes: List[Dict[str, Any]] = []
    for i, grp in enumerate(leaf_groups):
        dur = round(sum(u["duration_ms"] for u in grp), 2)
        off = grp[0]["offset_ms"]
        statuses = {u["status"] for u in grp}
        status = "error" if "error" in statuses else ("aborted" if "aborted" in statuses else "ok")
        actors = {u["actor"] for u in grp}
        actor = "user" if actors == {"user"} else ("mixed" if "user" in actors else "agent")
        cat = grp[0]["category"]
        bullets = [u["text"][:90] for u in grp[:8]]
        if len(grp) > 8:
            bullets.append(f"… 共 {len(grp)} 项操作")
        leaf_nodes.append({
            "node_id": f"L{depth}_{i:04d}",
            "level": depth,
            "order": i,
            "parent_id": None,
            "children_ids": [],
            "title": _make_leaf_title(grp),
            "summary": "；".join(u["text"][:50] for u in grp[:3]),
            "bullets": bullets,
            "outcome": "执行报错，需排查" if status == "error" else f"完成 {len(grp)} 项{_CAT_ZH.get(cat, '操作')}",
            "actor": actor,
            "category": cat,
            "started_at": grp[0].get("started_at"),
            "ended_at": grp[-1].get("ended_at"),
            "offset_ms": off,
            "duration_ms": dur,
            "status": status,
            "span_refs": [u["ref"] for u in grp],
            "metrics": {},
        })

    all_levels: Dict[int, List[Dict[str, Any]]] = {depth: leaf_nodes}

    # Roll up bottom-up from level (depth - 1) to 1
    for lvl in range(depth - 1, 0, -1):
        children = all_levels[lvl + 1]
        max_nodes = LEVEL_MAX_COUNTS[lvl]
        # Calibrated ratio: ~80-100 spans per L1 (so ~200 spans -> 2-3 L1, ~270 spans -> 3-4 L1)
        if lvl == 1:
            desired_max = max(1, min(8, math.ceil(len(spans) / 85)))
        else:
            desired_max = max(2, min(max_nodes, math.ceil(len(children) / 3.0)))
        groups = _chunk_items(children, desired_max, max_per_group=MAX_CHILDREN_PER_PARENT)
        cur_nodes: List[Dict[str, Any]] = []
        for idx, grp in enumerate(groups):
            nid = f"L{lvl}_{idx:03d}"
            for ch in grp:
                ch["parent_id"] = nid
            dur = round(sum(c["duration_ms"] for c in grp), 2)
            off = grp[0]["offset_ms"]
            actors = {c["actor"] for c in grp}
            actor = "user" if actors == {"user"} else ("mixed" if ("user" in actors or "mixed" in actors) else "agent")
            statuses = {c["status"] for c in grp}
            status = "error" if "error" in statuses else ("partial" if "partial" in statuses else "ok")
            # Dominant non-user category (no redundant "阶段1·" prefix; UI renders #1)
            cats = [c["category"] for c in grp if c["category"] != "user_input"] or [grp[0]["category"]]
            dom_cat = max(set(cats), key=cats.count)
            if lvl == 1:
                title = _CAT_ZH.get(dom_cat, "任务执行")
            else:
                first_hint = grp[0]["title"][:8]
                title = f"{_CAT_ZH.get(dom_cat, '任务')[:4]}：{first_hint}"
            span_refs: List[str] = []
            for c in grp:
                span_refs.extend(c["span_refs"])
            cur_nodes.append({
                "node_id": nid,
                "level": lvl,
                "order": idx,
                "parent_id": None,
                "children_ids": [c["node_id"] for c in grp],
                "title": title,
                "summary": " → ".join(c["title"] for c in grp[:4]),
                "bullets": [c["title"] for c in grp],
                "outcome": f"包含 {len(grp)} 个子项，总耗时 {dur / 1000:.1f}s",
                "actor": actor,
                "category": dom_cat,
                "started_at": grp[0].get("started_at"),
                "ended_at": grp[-1].get("ended_at"),
                "offset_ms": off,
                "duration_ms": dur,
                "status": status,
                "span_refs": span_refs,
                "metrics": {},
            })
        all_levels[lvl] = cur_nodes

    ordered_nodes: List[Dict[str, Any]] = []
    for lvl in range(1, depth + 1):
        ordered_nodes.extend(all_levels[lvl])

    return {
        "depth": depth,
        "level_labels": level_labels,
        "nodes": ordered_nodes,
        "provenance": "baseline",
    }


def build_empty_skeleton(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Build structure-only nodes with no semantic text.

    This is deliberately not a preview: titles, summaries, bullets and outcomes
    stay empty so a skeleton can never be mistaken for finished analysis. Only
    node ids, levels, parent links, timing and span refs are kept.
    """
    hierarchy = build_baseline_hierarchy(doc)
    for node in hierarchy.get("nodes") or []:
        node["title"] = ""
        node["summary"] = ""
        node["bullets"] = []
        node["outcome"] = ""
        node["metrics"] = {}
    hierarchy["provenance"] = "skeleton"
    return hierarchy


def validate_hierarchy(doc: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Validate hierarchy constraints. Returns (errors, warnings)."""
    errors: List[str] = []
    warnings: List[str] = []
    h = doc.get("hierarchy") or {}
    depth = h.get("depth", 3)
    nodes = h.get("nodes") or []

    if depth not in (3, 4):
        errors.append(f"Invalid hierarchy depth {depth}; must be 3 or 4.")
    if not nodes:
        errors.append("Hierarchy contains no semantic nodes.")

    by_id: Dict[str, Dict[str, Any]] = {}
    by_level: Dict[int, List[Dict[str, Any]]] = {}
    for n in nodes:
        nid = n.get("node_id")
        if nid in by_id:
            errors.append(f"Duplicate node_id: {nid}")
        by_id[nid] = n
        lvl = n.get("level")
        if lvl not in range(1, depth + 1):
            errors.append(f"Node {nid} has out-of-range level {lvl} (depth={depth})")
        by_level.setdefault(lvl, []).append(n)
        title = n.get("title", "")
        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in title)
        hard_cap = 20 if has_cjk else 60
        soft_cap = 15 if has_cjk else 40
        if len(title) > hard_cap:
            errors.append(f"Node {nid} title exceeds cap ({hard_cap} chars): ({len(title)}) {title}")
        elif len(title) > soft_cap:
            warnings.append(f"Node {nid} title > {soft_cap} chars ({len(title)}): {title}")

    for lvl, max_cnt in LEVEL_MAX_COUNTS.items():
        cnt = len(by_level.get(lvl, []))
        if cnt > max_cnt:
            warnings.append(f"Level {lvl} count {cnt} exceeds suggested soft scale {max_cnt}")

    for n in nodes:
        nid = n["node_id"]
        lvl = n.get("level")
        pid = n.get("parent_id")
        if lvl and lvl > 1:
            if not pid or pid not in by_id:
                errors.append(f"Orphan non-L1 node {nid} (level={lvl}) has missing/invalid parent_id={pid}")
        ch = n.get("children_ids") or []
        if len(ch) > MAX_CHILDREN_PER_PARENT:
            warnings.append(f"Node {nid} has {len(ch)} children (suggested <= {MAX_CHILDREN_PER_PARENT})")
        for cid in ch:
            if cid not in by_id:
                errors.append(f"Node {nid} references missing child {cid}")
            elif by_id[cid].get("parent_id") != nid:
                errors.append(f"Child {cid} parent_id mismatch (expected {nid}, got {by_id[cid].get('parent_id')})")

    return errors, warnings
