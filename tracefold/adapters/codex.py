"""Codex rollout JSONL adapter (~/.codex/sessions/**/*.jsonl)."""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from .base import (
    extract_atomic_ops,
    finalize_offsets_and_durations,
    parse_iso_ms,
    truncate_text,
    truncate_value,
)

_WRAPPER_MARKERS = (
    "<environment_context>",
    "<permissions instructions>",
    "<collaboration_mode>",
    "# AGENTS.md instructions",
    "<INSTRUCTIONS>",
)


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict):
                t = item.get("text") or item.get("input_text") or item.get("output_text") or ""
                if t:
                    parts.append(str(t))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return str(content or "")


def _is_system_wrapper(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    return any(stripped.startswith(m) or m in stripped[:220] for m in _WRAPPER_MARKERS)


def _unwrap_codex_tool_output(raw_out: Any) -> Tuple[str, Optional[int]]:
    """Unwrap Codex structured output arrays into clean text and optional detected exit_code."""
    detected_exit: Optional[int] = None
    items: List[Any] = []
    if isinstance(raw_out, str):
        stripped = raw_out.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            try:
                arr = json.loads(stripped)
                if isinstance(arr, list):
                    items = arr
            except Exception:
                pass
        if not items:
            return raw_out, None
    elif isinstance(raw_out, list):
        items = raw_out
    else:
        return json.dumps(raw_out, ensure_ascii=False), None

    parts: List[str] = []
    for x in items:
        txt = str(x.get("text", "")) if isinstance(x, dict) else str(x)
        if not txt:
            continue
        s = txt.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                inner = json.loads(s)
                if isinstance(inner, dict):
                    if isinstance(inner.get("exit_code"), int):
                        detected_exit = inner["exit_code"]
                    out_body = inner.get("output")
                    meta_bits = []
                    if inner.get("exit_code") is not None:
                        meta_bits.append(f"exit_code={inner['exit_code']}")
                    if inner.get("wall_time_seconds") is not None:
                        meta_bits.append(f"wall={inner['wall_time_seconds']:.2f}s")
                    header = f"[{' | '.join(meta_bits)}]" if meta_bits else ""
                    if out_body:
                        parts.append(f"{header}\n{out_body}".strip())
                    elif header:
                        parts.append(header)
                    continue
            except Exception:
                pass
        parts.append(txt)
    return "\n".join(parts) if parts else str(raw_out), detected_exit


def _detect_tool_error(output_text: str, exit_code: Optional[int] = None) -> bool:
    if exit_code is not None and exit_code != 0:
        return True
    if not output_text:
        return False
    # Check both head and tail of output so long logs don't hide trailing errors
    sample = (output_text[:1200] + "\n" + output_text[-1200:]).lower()
    if re.search(r'(?:"?exit[_\s]code"?\s*[:=]\s*[1-9]\d*)', sample):
        return True
    if "command failed" in sample or "traceback (most recent call last)" in sample:
        return True
    return False


def parse_codex_trace(
    filepath: str,
    *,
    title: Optional[str] = None,
    scenario: str = "general",
    max_output_chars: int = 8000,
    keep_encrypted: bool = False,
) -> Dict[str, Any]:
    """Parse a Codex rollout JSONL file into a standardized AgentTraceDocument (raw layer)."""
    meta: Dict[str, Any] = {
        "trace_id": os.path.splitext(os.path.basename(filepath))[0],
        "title": title or os.path.basename(filepath),
        "subtitle": "",
        "harness": "codex",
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
    pending_calls: Dict[str, Dict[str, Any]] = {}
    turn_index = 0
    seq = 0
    first_ts_str: Optional[str] = None
    last_ts_str: Optional[str] = None
    trace_start_ms: Optional[float] = None
    seen_user_texts: set[Tuple[int, str]] = set()
    first_real_user_prompt = ""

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

            rec_type = obj.get("type")
            payload = obj.get("payload") or {}
            if not isinstance(payload, dict):
                continue

            if not meta["model"]:
                model = payload.get("model") or payload.get("model_slug")
                if model:
                    meta["model"] = str(model)

            if rec_type == "session_meta":
                meta["trace_id"] = payload.get("session_id") or payload.get("id") or meta["trace_id"]
                meta["cwd"] = payload.get("cwd") or meta["cwd"]
                if payload.get("model") and not meta["model"]:
                    meta["model"] = str(payload["model"])
                meta["raw_meta"] = {
                    k: v
                    for k, v in payload.items()
                    if k not in ("base_instructions",)
                }
                continue

            if rec_type == "turn_context":
                turn_index += 1
                if payload.get("model"):
                    meta["model"] = payload["model"]
                if payload.get("cwd") and not meta["cwd"]:
                    meta["cwd"] = payload["cwd"]
                continue

            if rec_type == "token_usage_record":
                t_usage = payload.get("thread_token_usage") or {}
                if isinstance(t_usage, dict) and t_usage.get("total_tokens"):
                    meta["usage"]["input_tokens"] = int(t_usage.get("input_tokens") or 0)
                    meta["usage"]["output_tokens"] = int(t_usage.get("output_tokens") or 0)
                    meta["usage"]["cached_tokens"] = int(t_usage.get("cached_input_tokens") or 0)
                    meta["usage"]["reasoning_tokens"] = int(t_usage.get("reasoning_output_tokens") or 0)
                    meta["usage"]["total_tokens"] = int(t_usage.get("total_tokens") or 0)
                continue

            if rec_type == "event_msg":
                ev_type = payload.get("type")
                if ev_type == "token_count":
                    info = payload.get("info") or {}
                    total = info.get("total_token_usage") or {}
                    if isinstance(total, dict) and total.get("total_tokens"):
                        meta["usage"]["input_tokens"] = int(total.get("input_tokens") or 0)
                        meta["usage"]["output_tokens"] = int(total.get("output_tokens") or 0)
                        meta["usage"]["cached_tokens"] = int(total.get("cached_input_tokens") or 0)
                        meta["usage"]["reasoning_tokens"] = int(total.get("reasoning_output_tokens") or 0)
                        meta["usage"]["total_tokens"] = int(total.get("total_tokens") or 0)
                elif ev_type == "user_message":
                    msg_txt = str(payload.get("message") or "").strip()
                    if msg_txt and not _is_system_wrapper(msg_txt):
                        dedup_key = (turn_index, msg_txt[:120])
                        if dedup_key not in seen_user_texts:
                            seen_user_texts.add(dedup_key)
                            if not first_real_user_prompt:
                                first_real_user_prompt = msg_txt
                            meta["user_turn_count"] += 1
                            span_id = f"sp_{seq:04d}"
                            seq += 1
                            spans.append({
                                "span_id": span_id,
                                "parent_span_id": None,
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
                                "input": truncate_text(msg_txt, max_output_chars),
                                "output": None,
                                "summary": msg_txt.splitlines()[0][:120],
                                "atomic_ops": [],
                                "extensions": {"line_no": line_no, "source_event": "event_msg:user_message"},
                            })
                elif ev_type == "turn_aborted":
                    span_id = f"sp_{seq:04d}"
                    seq += 1
                    spans.append({
                        "span_id": span_id,
                        "parent_span_id": None,
                        "seq": seq - 1,
                        "turn_index": turn_index,
                        "kind": "system",
                        "openinference_kind": "AGENT",
                        "name": "turn_aborted",
                        "started_at": ts_str,
                        "ended_at": ts_str,
                        "_start_ms": ts_ms,
                        "_end_ms": ts_ms,
                        "duration_ms": float(payload.get("duration_ms") or 0.0),
                        "status": "aborted",
                        "input": payload.get("reason") or "aborted",
                        "output": None,
                        "summary": f"Turn aborted: {payload.get('reason', 'interrupted')}",
                        "atomic_ops": [],
                        "extensions": {"line_no": line_no, "turn_id": payload.get("turn_id")},
                    })
                continue

            if rec_type != "response_item":
                continue

            pt = payload.get("type")

            if pt == "message":
                role = payload.get("role")
                txt = _extract_message_text(payload.get("content")).strip()
                if not txt:
                    continue
                if role == "developer" or role == "system":
                    continue
                if role == "user":
                    if _is_system_wrapper(txt):
                        continue
                    dedup_key = (turn_index, txt[:120])
                    if dedup_key in seen_user_texts:
                        continue
                    seen_user_texts.add(dedup_key)
                    if not first_real_user_prompt:
                        first_real_user_prompt = txt
                    meta["user_turn_count"] += 1
                    span_id = f"sp_{seq:04d}"
                    seq += 1
                    spans.append({
                        "span_id": span_id,
                        "parent_span_id": None,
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
                        "extensions": {"line_no": line_no, "item_id": payload.get("id")},
                    })
                elif role == "assistant":
                    span_id = f"sp_{seq:04d}"
                    seq += 1
                    spans.append({
                        "span_id": span_id,
                        "parent_span_id": None,
                        "seq": seq - 1,
                        "turn_index": turn_index,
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
                        "extensions": {"line_no": line_no, "item_id": payload.get("id")},
                    })

            elif pt == "reasoning":
                summary_list = payload.get("summary") or []
                summary_txt = ""
                if isinstance(summary_list, list):
                    summary_txt = "\n".join(
                        str(x.get("text", x)) if isinstance(x, dict) else str(x)
                        for x in summary_list
                    ).strip()
                elif isinstance(summary_list, str):
                    summary_txt = summary_list.strip()
                # Skip completely empty encrypted-only reasoning pulses unless requested
                if not summary_txt and not keep_encrypted:
                    continue
                span_id = f"sp_{seq:04d}"
                seq += 1
                ext: Dict[str, Any] = {"line_no": line_no, "item_id": payload.get("id")}
                if keep_encrypted and payload.get("encrypted_content"):
                    ext["encrypted_content"] = payload["encrypted_content"]
                spans.append({
                    "span_id": span_id,
                    "parent_span_id": None,
                    "seq": seq - 1,
                    "turn_index": turn_index,
                    "kind": "reasoning",
                    "openinference_kind": "LLM",
                    "name": "reasoning",
                    "started_at": ts_str,
                    "ended_at": ts_str,
                    "_start_ms": ts_ms,
                    "_end_ms": ts_ms,
                    "duration_ms": 0.0,
                    "status": "ok",
                    "input": None,
                    "output": truncate_text(summary_txt or "[encrypted reasoning]", max_output_chars),
                    "summary": (summary_txt or "[encrypted reasoning]").splitlines()[0][:120],
                    "atomic_ops": [],
                    "extensions": ext,
                })

            elif pt in ("custom_tool_call", "function_call"):
                call_id = payload.get("call_id") or payload.get("id") or f"call_{line_no}"
                tool_name = payload.get("name") or "tool"
                raw_inp = payload.get("input") if pt == "custom_tool_call" else payload.get("arguments")
                parsed_inp = raw_inp
                if isinstance(raw_inp, str):
                    s = raw_inp.strip()
                    if s.startswith("{") and s.endswith("}"):
                        try:
                            parsed_inp = json.loads(s)
                        except Exception:
                            parsed_inp = raw_inp
                meta["tool_call_count"] += 1
                span_id = f"sp_{seq:04d}"
                seq += 1
                is_wait = tool_name.lower() in ("wait", "sleep")
                ops = extract_atomic_ops(span_id, tool_name, parsed_inp, 0.0)
                cmd_preview = ops[0]["command"] if ops else str(parsed_inp)[:120]
                span_obj: Dict[str, Any] = {
                    "span_id": span_id,
                    "parent_span_id": None,
                    "seq": seq - 1,
                    "turn_index": turn_index,
                    "kind": "wait" if is_wait else "tool",
                    "openinference_kind": "TOOL",
                    "name": tool_name,
                    "started_at": ts_str,
                    "ended_at": ts_str,
                    "_start_ms": ts_ms,
                    "_end_ms": ts_ms,
                    "duration_ms": 0.0,
                    "status": "ok",
                    "input": truncate_value(parsed_inp, max_output_chars),
                    "output": None,
                    "summary": cmd_preview.splitlines()[0][:120],
                    "atomic_ops": ops,
                    "extensions": {
                        "line_no": line_no,
                        "call_id": call_id,
                        "raw_type": pt,
                    },
                }
                spans.append(span_obj)
                pending_calls[call_id] = span_obj

            elif pt in ("custom_tool_call_output", "function_call_output"):
                call_id = payload.get("call_id") or payload.get("id")
                raw_out = payload.get("output")
                out_str, exit_code = _unwrap_codex_tool_output(raw_out)
                if call_id and call_id in pending_calls:
                    sp = pending_calls[call_id]
                    sp["ended_at"] = ts_str
                    sp["_end_ms"] = ts_ms
                    if ts_ms is not None and sp.get("_start_ms") is not None:
                        sp["duration_ms"] = max(0.0, ts_ms - sp["_start_ms"])
                    sp["output"] = truncate_text(out_str, max_output_chars)
                    if exit_code is not None:
                        sp["extensions"]["exit_code"] = exit_code
                    if _detect_tool_error(out_str, exit_code=exit_code):
                        sp["status"] = "error"
                    sp["extensions"]["output_line_no"] = line_no

    meta["turn_count"] = max(turn_index, 1) if spans else 0
    meta["started_at"] = first_ts_str
    meta["ended_at"] = last_ts_str
    meta["duration_ms"] = finalize_offsets_and_durations(spans, trace_start_ms)
    if not meta["subtitle"] and first_real_user_prompt:
        meta["subtitle"] = first_real_user_prompt.replace("\n", " ")[:120]

    return {
        "meta": meta,
        "spans": spans,
        "hierarchy": {"depth": 3, "level_labels": ["阶段 (L1)", "任务 (L2)", "意图 (L3)"], "nodes": []},
    }
