"""Base data helpers, timestamp parsing, truncation, and atomic command splitting."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


def parse_iso_ms(ts: Optional[str]) -> Optional[float]:
    """Parse an ISO-8601 timestamp string to Unix epoch milliseconds."""
    if not ts or not isinstance(ts, str):
        return None
    try:
        cleaned = ts.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp() * 1000.0
    except Exception:
        return None


def truncate_text(text: Any, max_chars: int = 8000) -> Any:
    """Truncate overly long text while preserving head and tail context."""
    if not isinstance(text, str) or max_chars <= 0 or len(text) <= max_chars:
        return text
    head = int(max_chars * 0.65)
    tail = max_chars - head - 80
    omitted = len(text) - head - tail
    return f"{text[:head]}\n\n... [truncated {omitted} chars] ...\n\n{text[-tail:]}"


def truncate_value(val: Any, max_chars: int = 8000) -> Any:
    """Recursively truncate strings inside dicts/lists so large structured inputs don't bloat HTML."""
    if isinstance(val, str):
        return truncate_text(val, max_chars)
    if isinstance(val, dict):
        return {k: truncate_value(v, max_chars) for k, v in val.items()}
    if isinstance(val, list):
        return [truncate_value(x, max_chars) for x in val[:100]]
    return val


def _split_shell_segments(cmd: str) -> List[str]:
    """Split a shell command string on top-level &&, ||, ;, or newlines (respecting quotes/heredocs)."""
    if not cmd or not isinstance(cmd, str):
        return []
    text = cmd.strip()
    if not text:
        return []
    # If it contains a heredoc (<<EOF / <<'EOF'), keep heredoc body attached to its command
    if "<<" in text:
        lines = text.splitlines()
        segments: List[str] = []
        buf: List[str] = []
        heredoc_end: Optional[str] = None
        for line in lines:
            if heredoc_end is not None:
                buf.append(line)
                if line.strip() == heredoc_end:
                    segments.append("\n".join(buf).strip())
                    buf = []
                    heredoc_end = None
                continue
            m = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", line)
            if m:
                heredoc_end = m.group(1)
                buf.append(line)
            else:
                if line.strip() and not line.strip().startswith("#"):
                    segments.append(line.strip())
        if buf:
            segments.append("\n".join(buf).strip())
        return [s for s in segments if s]

    segments = []
    cur: List[str] = []
    in_single = False
    in_double = False
    escape = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if escape:
            cur.append(ch)
            escape = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            cur.append(ch)
            escape = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            cur.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            cur.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch == "\n" or ch == ";":
                seg = "".join(cur).strip()
                if seg and not seg.startswith("#"):
                    segments.append(seg)
                cur = []
                i += 1
                continue
            if (ch == "&" and i + 1 < n and text[i + 1] == "&") or (
                ch == "|" and i + 1 < n and text[i + 1] == "|"
            ):
                seg = "".join(cur).strip()
                if seg and not seg.startswith("#"):
                    segments.append(seg)
                cur = []
                i += 2
                continue
        cur.append(ch)
        i += 1
    seg = "".join(cur).strip()
    if seg and not seg.startswith("#"):
        segments.append(seg)
    return segments


_EXPLORE_VERBS = {
    "ls", "find", "rg", "grep", "cat", "head", "tail", "sed", "awk", "wc",
    "stat", "file", "which", "pwd", "tree", "du", "df", "env", "printenv",
    "git status", "git log", "git diff", "git show", "git branch", "fc-list",
    "nvidia-smi", "lscpu", "free", "uname", "readlink", "realpath",
}
_EDIT_VERBS = {
    "apply_patch", "patch", "mv", "cp", "rm", "mkdir", "touch", "chmod",
    "tee", "perl", "sed -i", "git apply", "git checkout", "git commit",
}
_VERIFY_VERBS = {
    "pytest", "unittest", "ctest", "diff", "cmp", "pdfinfo", "pdftoppm",
    "pdftotext", "mutool", "check", "verify", "test", "curl",
}
_EXECUTE_VERBS = {
    "bash", "sh", "python", "python3", "make", "cmake", "ninja", "nvcc",
    "g++", "gcc", "xelatex", "lualatex", "pdflatex", "latexmk", "cargo",
    "npm", "node", "go", "docker", "git clone", "pip", "uv", "conda",
}


def classify_command(seg: str) -> Tuple[str, str, str]:
    """Return (verb, target, category) for a single atomic shell segment."""
    clean = seg.strip()
    # Strip leading env vars like FOO=bar cmd
    clean_no_env = re.sub(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)+", "", clean)
    tokens = clean_no_env.split()
    if not tokens:
        return ("exec", "", "execute")
    first = tokens[0].split("/")[-1]
    two = f"{first} {tokens[1]}" if len(tokens) > 1 else first

    # Extract a likely target path/file (skip CLI flags)
    target = ""
    for tok in tokens[1:]:
        cleaned_tok = tok.strip("'\"")
        if not cleaned_tok or cleaned_tok.startswith("-"):
            continue
        if cleaned_tok in ("&&", "||", "|", ";", ">", ">>", "2>&1", "2>/dev/null"):
            continue
        if "/" in cleaned_tok or "." in cleaned_tok:
            target = cleaned_tok[:80]
            break
    if not target:
        for tok in tokens[1:]:
            cleaned_tok = tok.strip("'\"")
            if cleaned_tok and not cleaned_tok.startswith("-") and cleaned_tok not in ("&&", "||", "|", ";", ">", ">>", "2>&1"):
                target = cleaned_tok[:60]
                break

    # Classify
    if first == "cd":
        return ("cd", target, "explore")
    if first == "sed" and "-i" in tokens:
        return ("sed -i", target, "edit")
    if ">" in clean_no_env and "2>&1" not in clean_no_env and "/dev/null" not in clean_no_env:
        if first in ("cat", "echo", "printf"):
            return (first, target, "edit")
    if two in _EXPLORE_VERBS or first in _EXPLORE_VERBS:
        return (two if two in _EXPLORE_VERBS else first, target, "explore")
    if two in _EDIT_VERBS or first in _EDIT_VERBS:
        return (two if two in _EDIT_VERBS else first, target, "edit")
    if first in _VERIFY_VERBS or "test" in first or "bench" in clean_no_env.lower():
        if "bench" in clean_no_env.lower() or "perf" in clean_no_env.lower() or "nsys" in first or "ncu" in first:
            return (first, target, "optimize")
        return (first, target, "verify")
    if two in _EXECUTE_VERBS or first in _EXECUTE_VERBS:
        return (two if two in _EXECUTE_VERBS else first, target, "execute")
    if first in ("sleep", "wait"):
        return (first, target, "wait")
    return (first[:32], target, "execute")


_JS_TOOL_HEAD_RE = re.compile(r"tools\.([a-zA-Z0-9_]+)\s*\(\s*\{")
_PATCH_FILE_RE = re.compile(r"\*\*\*\s+(?:Update|Add|Delete)\s+File:\s+([^\n\\'\"]+)")


def _extract_balanced_brace_obj(text: str, open_idx: int) -> Tuple[str, int]:
    """Extract a balanced {...} JS object literal starting at open_idx, respecting string quotes."""
    depth = 0
    in_str: Optional[str] = None
    escape = False
    n = len(text)
    for i in range(open_idx, n):
        ch = text[i]
        if escape:
            escape = False
            continue
        if in_str is not None:
            if ch == "\\":
                escape = True
            elif ch == in_str:
                in_str = None
            continue
        if ch in ('"', "'", "`"):
            in_str = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx : i + 1], i + 1
    return text[open_idx : min(n, open_idx + 400)], min(n, open_idx + 400)


def _unwrap_codex_js_exec(cmd_str: str) -> List[Tuple[str, str, str]]:
    """Unwrap Codex JS-repl exec blocks calling tools.exec_command / tools.write_stdin / apply_patch.

    Returns a list of (inner_tool, inner_cmd_or_target, raw_snippet).
    """
    if "tools." not in cmd_str and "*** Begin Patch" not in cmd_str:
        return []

    found: List[Tuple[str, str, str]] = []
    patch_files_all = [pf.strip() for pf in _PATCH_FILE_RE.findall(cmd_str)]
    emitted_patch_files = False
    if patch_files_all and "tools.apply_patch" not in cmd_str:
        for pf in patch_files_all:
            found.append(("apply_patch", pf, f"apply_patch {pf}"))
        emitted_patch_files = True

    pos = 0
    while True:
        m = _JS_TOOL_HEAD_RE.search(cmd_str, pos)
        if not m:
            break
        tname = m.group(1)
        brace_start = m.end() - 1
        arg_raw, next_pos = _extract_balanced_brace_obj(cmd_str, brace_start)
        pos = next_pos

        if tname == "exec_command":
            cm = re.search(r'cmd\s*:\s*"((?:[^"\\]|\\.)*)"', arg_raw, re.DOTALL)
            if not cm:
                cm = re.search(r"cmd\s*:\s*'((?:[^'\\]|\\.)*)'", arg_raw, re.DOTALL)
            if cm:
                try:
                    inner_cmd = json.loads('"' + cm.group(1).replace("\n", "\\n") + '"')
                except Exception:
                    inner_cmd = cm.group(1).replace('\\"', '"').replace("\\n", "\n")
                found.append(("exec_command", inner_cmd, inner_cmd))
            else:
                found.append(("exec_command", arg_raw[:200], arg_raw[:200]))
        elif tname == "write_stdin":
            sm = re.search(r"session_id\s*:\s*(\d+)", arg_raw)
            ym = re.search(r"yield_time_ms\s*:\s*(\d+)", arg_raw)
            ch = re.search(r'chars\s*:\s*"((?:[^"\\]|\\.)*)"', arg_raw)
            sid = sm.group(1) if sm else "?"
            chars = ch.group(1) if ch else ""
            if chars == "\\u0003":
                found.append(("write_stdin", f"Ctrl+C session {sid}", f"write_stdin(session={sid}, Ctrl+C)"))
            elif not chars:
                yt = f" {int(ym.group(1))//1000}s" if ym else ""
                found.append(("wait_stdin", f"poll session {sid}{yt}", f"write_stdin(session={sid}, poll{yt})"))
            else:
                found.append(("write_stdin", chars[:120], f"write_stdin(session={sid}, {chars[:80]})"))
        elif tname == "apply_patch":
            local_files = [pf.strip() for pf in _PATCH_FILE_RE.findall(arg_raw)]
            if local_files:
                for pf in local_files:
                    found.append(("apply_patch", pf, f"apply_patch {pf}"))
            elif patch_files_all and not emitted_patch_files:
                for pf in patch_files_all:
                    found.append(("apply_patch", pf, f"apply_patch {pf}"))
                emitted_patch_files = True
            else:
                found.append(("apply_patch", "patch", "apply_patch(...)"))
        else:
            found.append((tname, arg_raw[:120], f"{tname}({arg_raw[:120]})"))
    return found


def extract_atomic_ops(
    span_id: str,
    tool_name: str,
    tool_input: Any,
    duration_ms: float,
) -> List[Dict[str, Any]]:
    """Decompose a tool call into atomic operations (supports 1-to-many splitting & Codex JS-repl unwrapping)."""
    cmd_str = ""
    if isinstance(tool_input, dict):
        for k in ("cmd", "command", "script", "input"):
            if isinstance(tool_input.get(k), str):
                cmd_str = tool_input[k]
                break
        if not cmd_str and isinstance(tool_input.get("arguments"), str):
            cmd_str = tool_input["arguments"]
    elif isinstance(tool_input, str):
        stripped = tool_input.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    return extract_atomic_ops(span_id, tool_name, parsed, duration_ms)
            except Exception:
                pass
        cmd_str = tool_input

    lower_name = (tool_name or "").lower()
    if lower_name in ("exec", "bash", "shell", "run_command", "exec_command") and cmd_str:
        # 1. Try unwrapping Codex JS-repl multi-tool blocks first
        js_calls = _unwrap_codex_js_exec(cmd_str)
        if js_calls:
            raw_ops: List[Tuple[str, str, str, str]] = []
            for inner_tool, inner_val, snippet in js_calls:
                if inner_tool == "exec_command":
                    segs = _split_shell_segments(inner_val)
                    meaningful = [s for s in segs if not re.match(r"^(set\s+-[euox]+|cd\s+\S+)$", s.strip())] or segs[:1]
                    for seg in meaningful:
                        verb, target, cat = classify_command(seg)
                        raw_ops.append((verb, target, cat, seg))
                elif inner_tool == "apply_patch":
                    raw_ops.append(("apply_patch", inner_val, "edit", snippet))
                elif inner_tool == "wait_stdin":
                    raw_ops.append(("wait_stdin", inner_val, "wait", snippet))
                elif inner_tool == "write_stdin":
                    raw_ops.append(("write_stdin", inner_val, "execute", snippet))
                else:
                    cat = "explore" if any(k in inner_tool for k in ("read", "view", "search", "list")) else "execute"
                    raw_ops.append((inner_tool[:32], inner_val[:60], cat, snippet))
            if raw_ops:
                per_dur = round(duration_ms / len(raw_ops), 2) if duration_ms > 0 else 0.0
                return [
                    {
                        "op_id": f"{span_id}#op{idx}",
                        "index": idx,
                        "verb": verb,
                        "target": target,
                        "command": truncate_text(cmd, 600),
                        "category": cat,
                        "estimated_duration_ms": per_dur,
                    }
                    for idx, (verb, target, cat, cmd) in enumerate(raw_ops)
                ]

        # 2. Standard shell command splitting
        segments = _split_shell_segments(cmd_str)
        meaningful = [s for s in segments if not re.match(r"^(set\s+-[euox]+|cd\s+\S+)$", s.strip())]
        if not meaningful:
            meaningful = segments[:1]
        if not meaningful:
            return []
        per_dur = round(duration_ms / len(meaningful), 2) if duration_ms > 0 else 0.0
        ops: List[Dict[str, Any]] = []
        for idx, seg in enumerate(meaningful):
            verb, target, cat = classify_command(seg)
            ops.append({
                "op_id": f"{span_id}#op{idx}",
                "index": idx,
                "verb": verb,
                "target": target,
                "command": truncate_text(seg, 600),
                "category": cat,
                "estimated_duration_ms": per_dur,
            })
        return ops

    # Non-shell tool call: 1 atomic op
    cat = "execute"
    if any(k in lower_name for k in ("read", "list", "find", "grep", "search", "view", "glob")):
        cat = "explore"
    elif any(k in lower_name for k in ("write", "edit", "patch", "replace")):
        cat = "edit"
    elif "wait" in lower_name:
        cat = "wait"
    elif "user" in lower_name or "ask" in lower_name:
        cat = "user_input"
    target = ""
    if isinstance(tool_input, dict):
        for k in ("path", "file_path", "Path", "TargetFile", "url", "query"):
            if isinstance(tool_input.get(k), str):
                target = tool_input[k][:80]
                break
    return [{
        "op_id": f"{span_id}#op0",
        "index": 0,
        "verb": tool_name or "tool",
        "target": target,
        "command": truncate_text(cmd_str or json.dumps(tool_input, ensure_ascii=False)[:400], 600),
        "category": cat,
        "estimated_duration_ms": round(duration_ms, 2),
    }]


def finalize_offsets_and_durations(spans: List[Dict[str, Any]], trace_start_ms: Optional[float]) -> float:
    """Ensure every span has consistent offset_ms and non-negative duration_ms; return total trace duration."""
    if not spans:
        return 0.0
    valid_starts = [s["_start_ms"] for s in spans if s.get("_start_ms") is not None]
    if trace_start_ms is None and valid_starts:
        trace_start_ms = min(valid_starts)
    if trace_start_ms is None:
        trace_start_ms = 0.0

    max_end = trace_start_ms
    for i, s in enumerate(spans):
        st = s.get("_start_ms")
        en = s.get("_end_ms")
        if st is None:
            st = trace_start_ms
        if en is None:
            # Estimate from next span timestamp if available and reasonable (< 120s)
            if i + 1 < len(spans) and spans[i + 1].get("_start_ms") is not None:
                nxt = spans[i + 1]["_start_ms"]
                delta = nxt - st
                if 0 <= delta <= 120_000:
                    en = nxt
                else:
                    en = st
            else:
                en = st
        dur = max(0.0, en - st)
        if s.get("duration_ms", 0) > 0:
            dur = float(s["duration_ms"])
            en = st + dur
        s["offset_ms"] = round(max(0.0, st - trace_start_ms), 2)
        s["duration_ms"] = round(dur, 2)
        # Update atomic op estimated durations if needed
        ops = s.get("atomic_ops") or []
        if ops and dur > 0:
            per = round(dur / len(ops), 2)
            for op in ops:
                op["estimated_duration_ms"] = per
        if en > max_end:
            max_end = en

    # Clean internal helper keys
    for s in spans:
        s.pop("_start_ms", None)
        s.pop("_end_ms", None)

    return round(max(0.0, max_end - trace_start_ms), 2)
