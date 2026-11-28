"""Semantic quality gates for aggregated trace hierarchies.

`tracefold.aggregator.hierarchy.validate_hierarchy` only checks structural constraints
(node counts, parent links, title length).  A hierarchy can pass that validator
while still being a mechanical baseline such as ``阶段1·查看与定位`` /
``包含 3 个子项，总耗时 12s``.  This module checks whether the hierarchy
actually carries trace-specific meaning.

The rules are intentionally conservative: they accept the hand-written
examples in ``examples/bundle.json`` and reject the auto-baseline output that
used to be published into ``aggregated/``.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

CATEGORY_TITLES = {
    "查看与定位",
    "分析与规划",
    "修改代码配置",
    "执行构建运行",
    "验证结果输出",
    "排查报错根因",
    "性能压测调优",
    "用户指令输入",
    "等待后台执行",
    "汇总结论回复",
    "任务执行",
    "执行操作",
}

# Category labels, stage numbers and truncated category prefixes are placeholders,
# not semantic titles.
GENERIC_TITLE_RE = re.compile(
    r"^(?:"
    r"阶段\s*\d+|Phase\s*\d+|Step\s*\d+|第\s*\d+\s*阶段|"
    r"查看与定位|查看与定|分析与规划|修改代码配置|修改代码|"
    r"执行构建运行|执行构建|验证结果输出|验证结果|"
    r"排查报错根因|排查报错|性能压测调优|用户指令输入|"
    r"等待后台执行|等待后台|汇总结论回复|汇总结论|"
    r"任务执行|执行操作|阶段"
    r")(?:$|[·：:\s])"
)

GENERIC_OUTCOME_RE = re.compile(
    r"^(?:包含\s*\d+\s*个子项|完成\s*\d+\s*项|执行报错，需排查\s*$)"
)

MECHANICAL_SUMMARY_RE = re.compile(r"(?:^|\s)(?:→|->)(?:\s|$)")
ELLIPSIS_RE = re.compile(r"(?:…|\.{3,})")

# At least one concrete token: issue number, file path, symbol, command, error
# code, metric, quoted text, or a plain number.
EVIDENCE_RE = re.compile(
    r"(?:"
    r"#\d+|`[^`]+`|/[\w./-]+|"
    r"[A-Za-z_][A-Za-z0-9_.-]*\.[A-Za-z0-9]+|"
    r"[A-Za-z_][A-Za-z0-9_]{2,}|"
    r"\d+(?:\.\d+)?(?:ms|s|%|GB|MB|KB|个|次|项)?"
    r")"
)


def _as_text(n: Dict[str, Any]) -> str:
    parts: List[str] = [
        str(n.get("title") or ""),
        str(n.get("summary") or ""),
        str(n.get("outcome") or ""),
    ]
    parts.extend(str(b) for b in (n.get("bullets") or []))
    return "\n".join(parts)


def check_semantic_quality(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Return verdict/errors/warnings for one AgentTraceDocument."""
    hierarchy = doc.get("hierarchy") or {}
    nodes = hierarchy.get("nodes") or []
    provenance = hierarchy.get("provenance")

    errors: List[str] = []
    warnings: List[str] = []
    stats: Dict[str, Any] = {
        "node_count": len(nodes),
        "bad_node_count": 0,
        "generic_title_count": 0,
        "generic_outcome_count": 0,
        "mechanical_summary_count": 0,
        "missing_outcome_count": 0,
        "missing_evidence_count": 0,
        "empty_node_count": 0,
        "duplicate_title_count": 0,
        "bad_node_ratio": 0.0,
    }

    if not nodes:
        errors.append("hierarchy 中没有语义节点")
    if provenance == "baseline":
        errors.append("hierarchy.provenance=baseline：这是自动基线，不是语义聚合结果")
    elif provenance == "skeleton":
        errors.append("hierarchy.provenance=skeleton：这是内容为空的骨架，不是语义聚合结果")
    elif provenance is None:
        warnings.append("hierarchy.provenance 缺失，无法区分人工语义层与自动基线")
    elif provenance != "semantic":
        warnings.append(f"未知的 hierarchy.provenance={provenance!r}")

    bad_nodes = set()
    titles_by_level: Dict[Any, List[str]] = {}
    for n in nodes:
        nid = str(n.get("node_id") or "?")
        level = n.get("level")
        title = str(n.get("title") or "").strip()
        summary = str(n.get("summary") or "").strip()
        outcome = str(n.get("outcome") or "").strip()
        bullet_text = "\n".join(str(b) for b in (n.get("bullets") or []))

        if not title:
            errors.append(f"{nid} 标题为空")
            bad_nodes.add(nid)
        elif title in CATEGORY_TITLES or GENERIC_TITLE_RE.match(title):
            errors.append(f"{nid} 标题是分类/阶段占位：{title!r}")
            stats["generic_title_count"] += 1
            bad_nodes.add(nid)
        if ELLIPSIS_RE.search(title):
            errors.append(f"{nid} 标题包含省略/截断：{title!r}")
            bad_nodes.add(nid)

        if not summary:
            errors.append(f"{nid} summary 为空")
            bad_nodes.add(nid)
        elif MECHANICAL_SUMMARY_RE.search(summary):
            errors.append(f"{nid} summary 是子标题拼接（含 →），不是语义描述")
            stats["mechanical_summary_count"] += 1
            bad_nodes.add(nid)

        if not outcome:
            errors.append(f"{nid} 缺少 outcome 结论")
            stats["missing_outcome_count"] += 1
            bad_nodes.add(nid)
        elif GENERIC_OUTCOME_RE.match(outcome):
            errors.append(f"{nid} outcome 是计数/耗时占位：{outcome!r}")
            stats["generic_outcome_count"] += 1
            bad_nodes.add(nid)

        if not EVIDENCE_RE.search("\n".join([summary, bullet_text, outcome])):
            warnings.append(f"{nid} 缺少具体证据（文件/符号/命令/错误码/数值）")
            stats["missing_evidence_count"] += 1

        if not (n.get("children_ids") or n.get("span_refs")):
            errors.append(f"{nid} 既没有子节点也没有 span_refs（空节点）")
            stats["empty_node_count"] += 1
            bad_nodes.add(nid)

        titles_by_level.setdefault(level, []).append(title)

    for level, titles in titles_by_level.items():
        repeated = {t for t in titles if t and titles.count(t) > 1}
        for title in sorted(repeated):
            warnings.append(f"L{level} 出现重复标题：{title!r}")
            stats["duplicate_title_count"] += 1

    total = len(nodes) or 1
    stats["bad_node_count"] = len(bad_nodes)
    stats["bad_node_ratio"] = round(len(bad_nodes) / total, 3)

    if provenance == "baseline" or stats["bad_node_ratio"] >= 0.5:
        verdict = "baseline"
    elif errors or stats["bad_node_ratio"] >= 0.2:
        verdict = "weak"
    else:
        verdict = "semantic"

    return {
        "verdict": verdict,
        "provenance": provenance,
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
    }


def summarize_quality(result: Dict[str, Any]) -> Dict[str, Any]:
    """Compact quality annotation safe to embed in the viewer payload."""
    samples = (result.get("errors") or [])[:3] + (result.get("warnings") or [])[:2]
    return {
        "verdict": result.get("verdict"),
        "provenance": result.get("provenance"),
        "error_count": len(result.get("errors") or []),
        "warning_count": len(result.get("warnings") or []),
        "bad_node_ratio": (result.get("stats") or {}).get("bad_node_ratio", 0.0),
        "samples": samples,
    }


__all__ = [
    "check_semantic_quality",
    "summarize_quality",
    "GENERIC_TITLE_RE",
    "GENERIC_OUTCOME_RE",
]
