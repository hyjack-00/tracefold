"""HY / OpenInference / Generic JSON & JSONL adapter."""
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


def parse_hy_or_generic_trace(
    filepath: str,
    *,
    harness: str = "hy",
    title: Optional[str] = None,
    scenario: str = "general",
    max_output_chars: int = 8000,
) -> Dict[str, Any]:
    """Parse HY / OpenInference / Generic JSON or JSONL trace into AgentTraceDocument."""
    with open(filepath, "r", encoding="utf-8") as fh:
        raw_text = fh.read().strip()

    records: List[Dict[str, Any]] = []
    parsed_whole = False
    if raw_text.startswith("{") or raw_text.startswith("["):
        try:
            parsed = json.loads(raw_text)
            parsed_whole = True
            if isinstance(parsed, dict):
                if "meta" in parsed and "spans" in parsed:
                    return parsed
                records = parsed.get("spans") or parsed.get("events") or parsed.get("messages") or [parsed]
            elif isinstance(parsed, list):
                records = parsed
        except json.JSONDecodeError:
            parsed_whole = False
    if not parsed_whole:
        for line in raw_text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    meta: Dict[str, Any] = {
        "trace_id": os.path.splitext(os.path.basename(filepath))[0],
        "title": title or os.path.basename(filepath),
        "subtitle": "",
        "harness": harness,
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
        "raw_meta": {},
    }

    spans: List[Dict[str, Any]] = []
    seq = 0
    turn_index = 0
    first_ts_str: Optional[str] = None
    last_ts_str: Optional[str] = None
    trace_start_ms: Optional[float] = None

    prev_session: Optional[str] = None
    for idx, raw_rec in enumerate(records):
        if not isinstance(raw_rec, dict):
            continue
        # Support wrapped public tool exports: {"record": {...}, "case_ids": [...]}
        rec = raw_rec.get("record") if isinstance(raw_rec.get("record"), dict) else raw_rec
        attrs = rec.get("attributes") or {}
        paired_out = rec.get("paired_output") if isinstance(rec.get("paired_output"), dict) else None

        ts_str = rec.get("timestamp") or rec.get("started_at") or rec.get("start_time")
        end_str = (
            (paired_out.get("timestamp") if paired_out else None)
            or rec.get("ended_at")
            or rec.get("end_time")
            or ts_str
        )
        ts_ms = parse_iso_ms(ts_str)
        end_ms = parse_iso_ms(end_str)
        if ts_str and first_ts_str is None:
            first_ts_str = ts_str
            trace_start_ms = ts_ms
        if end_str:
            last_ts_str = end_str

        # Increment turn_index when source_session changes in exported traces
        src_sess = rec.get("source_session")
        if src_sess and src_sess != prev_session:
            turn_index += 1
            prev_session = src_sess

        model = rec.get("model") or attrs.get("gen_ai.request.model") or attrs.get("llm.model_name")
        if model and not meta["model"]:
            meta["model"] = str(model)

        # Accumulate OTel GenAI / OpenInference token usage if present
        in_tok = int(attrs.get("gen_ai.usage.input_tokens") or attrs.get("llm.token_count.prompt") or rec.get("input_tokens") or 0)
        out_tok = int(attrs.get("gen_ai.usage.output_tokens") or attrs.get("llm.token_count.completion") or rec.get("output_tokens") or 0)
        tot_tok = int(attrs.get("llm.token_count.total") or rec.get("total_tokens") or (in_tok + out_tok))
        if in_tok or out_tok or tot_tok:
            meta["usage"]["input_tokens"] += in_tok
            meta["usage"]["output_tokens"] += out_tok
            meta["usage"]["total_tokens"] += tot_tok

        # Infer kind from OpenInference, tool export, role, or type
        oi_kind = str(attrs.get("openinference.span.kind") or rec.get("openinference_kind") or "").upper()
        role = str(rec.get("role") or rec.get("type") or rec.get("kind") or "").lower()

        if oi_kind == "TOOL" or role in ("tool", "tool_call", "function_call", "call") or rec.get("tool"):
            kind = "tool"
            oi_norm = "TOOL"
            meta["tool_call_count"] += 1
        elif role in ("user", "human", "user_message"):
            kind = "user"
            oi_norm = "USER"
            turn_index += 1
            meta["user_turn_count"] += 1
        elif role in ("reasoning", "thinking", "thought"):
            kind = "reasoning"
            oi_norm = "LLM"
        elif role in ("wait", "sleep"):
            kind = "wait"
            oi_norm = "TOOL"
        else:
            kind = "assistant"
            oi_norm = "LLM"

        name = str(rec.get("tool") or rec.get("name") or rec.get("tool_name") or role or kind)
        inp = (
            rec.get("command")
            or rec.get("input")
            or rec.get("arguments")
            or (rec.get("content") if kind in ("user", "tool") else None)
        )
        out = (
            (paired_out.get("output") or paired_out.get("summary") or paired_out) if paired_out else None
        ) or rec.get("output") or rec.get("result") or (rec.get("content") if kind in ("assistant", "reasoning") else None)

        dur = float(rec.get("duration_ms") or 0.0)
        if dur == 0.0 and ts_ms is not None and end_ms is not None and end_ms >= ts_ms:
            dur = max(0.0, end_ms - ts_ms)
        if dur == 0.0 and isinstance(rec.get("result_states"), list):
            wall_sum = sum(float(rs.get("wall_time_seconds") or 0.0) for rs in rec["result_states"] if isinstance(rs, dict))
            if wall_sum > 0:
                dur = round(wall_sum * 1000.0, 2)

        is_err = bool(rec.get("error") or rec.get("status") == "error")
        if not is_err and isinstance(rec.get("result_states"), list):
            is_err = any(
                isinstance(rs, dict) and isinstance(rs.get("exit_code"), int) and rs["exit_code"] != 0
                for rs in rec["result_states"]
            )

        span_id = f"sp_{seq:04d}"
        seq += 1
        ops = extract_atomic_ops(span_id, name, inp, dur) if kind == "tool" else []
        preview_src = ops[0]["command"] if ops else str(inp or out or name)
        spans.append({
            "span_id": span_id,
            "parent_span_id": rec.get("parent_span_id") or rec.get("parent_id"),
            "seq": seq - 1,
            "turn_index": max(turn_index, 1),
            "kind": kind,
            "openinference_kind": oi_norm,
            "name": name,
            "started_at": ts_str,
            "ended_at": end_str,
            "_start_ms": ts_ms,
            "_end_ms": end_ms,
            "duration_ms": dur,
            "status": "error" if is_err else "ok",
            "input": truncate_value(inp, max_output_chars),
            "output": truncate_value(out, max_output_chars),
            "summary": preview_src.splitlines()[0][:120] if preview_src else name,
            "atomic_ops": ops,
            "extensions": {
                "record_index": idx,
                "source_session": src_sess,
                "case_ids": raw_rec.get("case_ids") or rec.get("case_ids"),
                "attributes": attrs,
            },
        })

    meta["turn_count"] = max(turn_index, 1) if spans else 0
    meta["started_at"] = first_ts_str
    meta["ended_at"] = last_ts_str
    meta["duration_ms"] = finalize_offsets_and_durations(spans, trace_start_ms)
    return {
        "meta": meta,
        "spans": spans,
        "hierarchy": {"depth": 3, "level_labels": ["阶段 (L1)", "任务 (L2)", "意图 (L3)"], "nodes": []},
    }
