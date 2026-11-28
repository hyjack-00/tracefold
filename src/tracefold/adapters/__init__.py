"""Unified Trace Adapter Registry with auto-format sniffing."""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

from .claude_code import parse_claude_code_trace
from .codex import parse_codex_trace
from .hy_generic import parse_hy_or_generic_trace


def detect_harness(filepath: str) -> str:
    """Sniff the first few JSON lines of a trace file to determine its harness format."""
    try:
        with open(filepath, "r", encoding="utf-8") as fh:
            for _ in range(12):
                line = fh.readline()
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    break
                t = obj.get("type", "")
                if t in ("session_meta", "turn_context", "response_item", "token_usage_record", "world_state"):
                    return "codex"
                if t in ("queue-operation", "atis-latch", "cost-state", "file-history-snapshot") or (
                    "parentUuid" in obj and "sessionId" in obj
                ):
                    return "claude_code"
                if "meta" in obj and "spans" in obj:
                    return "unified"
    except Exception:
        pass
    return "hy"


def load_trace(
    filepath: str,
    *,
    harness: Optional[str] = None,
    title: Optional[str] = None,
    scenario: str = "general",
    max_output_chars: int = 8000,
) -> Dict[str, Any]:
    """Load and normalize any supported trace file into AgentTraceDocument."""
    detected = harness or detect_harness(filepath)
    if detected == "codex":
        return parse_codex_trace(filepath, title=title, scenario=scenario, max_output_chars=max_output_chars)
    if detected in ("claude_code", "multica"):
        return parse_claude_code_trace(filepath, title=title, scenario=scenario, max_output_chars=max_output_chars)
    return parse_hy_or_generic_trace(
        filepath,
        harness="generic" if detected == "unified" else detected,
        title=title,
        scenario=scenario,
        max_output_chars=max_output_chars,
    )
