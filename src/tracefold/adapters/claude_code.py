"""Claude Code & Multica JSONL adapter (~/.claude/projects/**/*.jsonl)."""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from .base import (
    extract_atomic_ops,
    finalize_offsets_and_durations,
    parse_iso_ms,
    truncate_text,
    truncate_value,
)


def parse_claude_code_trace(
    filepath: str,
    *,
    title: Optional[str] = None,
    scenario: str = "general",
    max_output_chars: int = 8000,
) -> Dict[str, Any]:
    """Parse a Claude Code / Multica session JSONL into a standardized AgentTraceDocument."""
    is_multica = "multica" in filepath.lower()
    meta: Dict[str, Any] = {
        "trace_id": os.path.splitext(os.path.basename(filepath))[0],
        "title": title or os.path.basename(filepath),
        "subtitle": "",
        "harness": "multica" if is_multica else "claude_code",
        "scenario": scenario,
        "model": "",
        "cwd": "",
        "source_file": os.path.abspath(filepath),
        "started_at": None,
        "ended_at": None,
        "duration_ms": 0.0,
        "turn_count": 0,
        "tool_call_count": 0,
        "user_turn_count": 0,
        "usage": {
            "input_tokens": 0,
            "output_tokens": 0,
            "cached_tokens": 0,
            "reasoning_tokens": 0,
            "total_tokens": 0,
            "cost_usd": None,
        },
        "raw_meta": {"multica_wrapped": is_multica},
    }

    spans: List[Dict[str, Any]] = []
    pending_tools: Dict[str, Dict[str, Any]] = {}
    seq = 0
    turn_index = 0
    first_ts_str: Optional[str] = None
    last_ts_str: Optional[str] = None
    trace_start_ms: Optional[float] = None
    first_user_prompt = ""
    cost_duration_ms: Optional[float] = None

    with open(filepath, "r", encoding="utf-8") as fh:
        for line_no, raw_line in enumerate(fh, start=1):
            raw_line = raw_line.strip()
            if not raw_line:
                continue
            try:
                obj = json.loads(raw_line)
            except json.JSONDecodeError:
                continue

            ts_str = obj.get("timestamp")
            ts_ms = parse_iso_ms(ts_str)
            if ts_str and first_ts_str is None:
                first_ts_str = ts_str
                trace_start_ms = ts_ms
            if ts_str:
                last_ts_str = ts_str

            if obj.get("sessionId") and meta["trace_id"] == os.path.splitext(os.path.basename(filepath))[0]:
                meta["trace_id"] = obj["sessionId"]
            if obj.get("cwd") and not meta["cwd"]:
                meta["cwd"] = obj["cwd"]

            rec_type = obj.get("type")

            if rec_type == "cost-state":
                if obj.get("totalCostUSD") is not None:
                    meta["usage"]["cost_usd"] = float(obj["totalCostUSD"])
                if obj.get("totalDuration") is not None:
                    cost_duration_ms = float(obj["totalDuration"])
                meta["raw_meta"]["cost_state"] = {
                    k: obj.get(k)
                    for k in ("totalCostUSD", "totalAPIDuration", "totalToolDuration", "totalDuration", "totalLinesAdded", "totalLinesRemoved")
                    if k in obj
                }
                continue

            if rec_type == "user":
                msg = obj.get("message") or {}
                content = msg.get("content")
                if isinstance(content, str):
                    txt = content.strip()
                    if txt:
                        turn_index += 1
                        meta["user_turn_count"] += 1
                        if not first_user_prompt:
                            first_user_prompt = txt
                        span_id = f"sp_{seq:04d}"
                        seq += 1
                        spans.append({
                            "span_id": span_id,
                            "parent_span_id": obj.get("parentUuid"),
                            "seq": seq - 1,
                            "turn_index": turn_index,
                            "kind": "user",
                            "openinference_kind": "USER",
                            "name": "user_message",
                            "started_at": ts_str,
                            "ended_at": ts_str,
                            "_start_ms": ts_ms,
                            "_end_ms": ts_ms,
                            "duration_ms": 0.0,
                            "status": "ok",
                            "input": truncate_text(txt, max_output_chars),
                            "output": None,
                            "summary": txt.splitlines()[0][:120],
                            "atomic_ops": [],
                            "extensions": {"line_no": line_no, "uuid": obj.get("uuid"), "isSidechain": obj.get("isSidechain")},
                        })
                elif isinstance(content, list):
                    text_parts: List[str] = []
                    for blk in content:
                        if not isinstance(blk, dict):
                            continue
                        btype = blk.get("type")
                        if btype == "tool_result":
                            tid = blk.get("tool_use_id")
                            res_content = blk.get("content")
                            res_str = res_content if isinstance(res_content, str) else json.dumps(res_content, ensure_ascii=False)
                            if tid and tid in pending_tools:
                                sp = pending_tools[tid]
                                sp["ended_at"] = ts_str
                                sp["_end_ms"] = ts_ms
                                if ts_ms is not None and sp.get("_start_ms") is not None:
                                    sp["duration_ms"] = max(0.0, ts_ms - sp["_start_ms"])
                                sp["output"] = truncate_text(res_str, max_output_chars)
                                if blk.get("is_error"):
                                    sp["status"] = "error"
                        elif btype == "text" and blk.get("text"):
                            text_parts.append(str(blk["text"]))
                    if text_parts:
                        joined = "\n".join(text_parts).strip()
                        turn_index += 1
                        meta["user_turn_count"] += 1
                        if not first_user_prompt:
                            first_user_prompt = joined
                        span_id = f"sp_{seq:04d}"
                        seq += 1
                        spans.append({
                            "span_id": span_id,
                            "parent_span_id": obj.get("parentUuid"),
                            "seq": seq - 1,
                            "turn_index": turn_index,
                            "kind": "user",
                            "openinference_kind": "USER",
                            "name": "user_message",
                            "started_at": ts_str,
                            "ended_at": ts_str,
                            "_start_ms": ts_ms,
                            "_end_ms": ts_ms,
                            "duration_ms": 0.0,
                            "status": "ok",
                            "input": truncate_text(joined, max_output_chars),
                            "output": None,
                            "summary": joined.splitlines()[0][:120],
                            "atomic_ops": [],
                            "extensions": {"line_no": line_no, "uuid": obj.get("uuid")},
                        })

            elif rec_type == "assistant":
                msg = obj.get("message") or {}
                if msg.get("model"):
                    meta["model"] = msg["model"]
                u = msg.get("usage") or {}
                if isinstance(u, dict):
                    meta["usage"]["input_tokens"] += int(u.get("input_tokens") or 0)
                    meta["usage"]["output_tokens"] += int(u.get("output_tokens") or 0)
                    meta["usage"]["cached_tokens"] += int(u.get("cache_read_input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0)
                    meta["usage"]["total_tokens"] = (
                        meta["usage"]["input_tokens"]
                        + meta["usage"]["output_tokens"]
                        + meta["usage"]["cached_tokens"]
                    )

                content = msg.get("content") or []
                if isinstance(content, str):
                    content = [{"type": "text", "text": content}]
                for blk in content:
                    if not isinstance(blk, dict):
                        continue
                    btype = blk.get("type")
                    if btype == "thinking":
                        think_txt = str(blk.get("thinking") or "").strip()
                        if not think_txt:
                            continue
                        span_id = f"sp_{seq:04d}"
                        seq += 1
                        spans.append({
                            "span_id": span_id,
                            "parent_span_id": obj.get("parentUuid"),
                            "seq": seq - 1,
                            "turn_index": max(turn_index, 1),
                            "kind": "reasoning",
                            "openinference_kind": "LLM",
                            "name": "thinking",
                            "started_at": ts_str,
                            "ended_at": ts_str,
                            "_start_ms": ts_ms,
                            "_end_ms": ts_ms,
                            "duration_ms": 0.0,
                            "status": "ok",
                            "input": None,
                            "output": truncate_text(think_txt, max_output_chars),
                            "summary": think_txt.splitlines()[0][:120],
                            "atomic_ops": [],
                            "extensions": {"line_no": line_no, "uuid": obj.get("uuid")},
                        })
                    elif btype == "text":
                        txt = str(blk.get("text") or "").strip()
                        if not txt:
                            continue
                        span_id = f"sp_{seq:04d}"
                        seq += 1
                        spans.append({
                            "span_id": span_id,
                            "parent_span_id": obj.get("parentUuid"),
                            "seq": seq - 1,
                            "turn_index": max(turn_index, 1),
                            "kind": "assistant",
                            "openinference_kind": "LLM",
                            "name": "assistant_message",
                            "started_at": ts_str,
                            "ended_at": ts_str,
                            "_start_ms": ts_ms,
                            "_end_ms": ts_ms,
                            "duration_ms": 0.0,
                            "status": "ok",
                            "input": None,
                            "output": truncate_text(txt, max_output_chars),
                            "summary": txt.splitlines()[0][:120],
                            "atomic_ops": [],
                            "extensions": {"line_no": line_no, "uuid": obj.get("uuid")},
                        })
                    elif btype == "tool_use":
                        tid = blk.get("id") or f"tool_{line_no}_{seq}"
                        tname = blk.get("name") or "tool"
                        tinp = blk.get("input")
                        meta["tool_call_count"] += 1
                        span_id = f"sp_{seq:04d}"
                        seq += 1
                        ops = extract_atomic_ops(span_id, tname, tinp, 0.0)
                        cmd_preview = ops[0]["command"] if ops else str(tinp)[:120]
                        sp_obj: Dict[str, Any] = {
                            "span_id": span_id,
                            "parent_span_id": obj.get("parentUuid"),
                            "seq": seq - 1,
                            "turn_index": max(turn_index, 1),
                            "kind": "tool",
                            "openinference_kind": "TOOL",
                            "name": tname,
                            "started_at": ts_str,
                            "ended_at": ts_str,
                            "_start_ms": ts_ms,
                            "_end_ms": ts_ms,
                            "duration_ms": 0.0,
                            "status": "ok",
                            "input": truncate_value(tinp, max_output_chars),
                            "output": None,
                            "summary": cmd_preview.splitlines()[0][:120],
                            "atomic_ops": ops,
                            "extensions": {"line_no": line_no, "tool_use_id": tid, "uuid": obj.get("uuid")},
                        }
                        spans.append(sp_obj)
                        pending_tools[tid] = sp_obj

    meta["turn_count"] = max(turn_index, 1) if spans else 0
    meta["started_at"] = first_ts_str
    meta["ended_at"] = last_ts_str
    # Attribute LLM thinking/response latency backwards from previous event (not to user prompt!)
    for i in range(1, len(spans)):
        cur = spans[i]
        prev = spans[i - 1]
        if cur["kind"] in ("reasoning", "assistant") and cur.get("duration_ms", 0) == 0:
            if cur.get("_start_ms") is not None and prev.get("_end_ms") is not None:
                delta = cur["_start_ms"] - prev["_end_ms"]
                if 0 < delta <= 300_000:
                    cur["duration_ms"] = round(delta, 2)
                    cur["_start_ms"] = prev["_end_ms"]
    # Keep user spans at 0ms unless explicitly timed
    for sp in spans:
        if sp["kind"] == "user":
            sp["_end_ms"] = sp.get("_start_ms")
            sp["duration_ms"] = 0.0
    computed_dur = finalize_offsets_and_durations(spans, trace_start_ms)
    meta["duration_ms"] = max(computed_dur, cost_duration_ms or 0.0)
    if not meta["subtitle"] and first_user_prompt:
        meta["subtitle"] = first_user_prompt.replace("\n", " ")[:120]

    return {
        "meta": meta,
        "spans": spans,
        "hierarchy": {"depth": 3, "level_labels": ["阶段 (L1)", "任务 (L2)", "意图 (L3)"], "nodes": []},
    }
