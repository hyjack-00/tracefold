"""Comprehensive unit & integration tests for adapters, atomic splitting, 10x hierarchy, and HTML generation."""
from __future__ import annotations

import json
import os
import tempfile
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from tracefold.adapters import detect_harness, load_trace
from tracefold.adapters.base import extract_atomic_ops, truncate_value
from tracefold.adapters.codex import _detect_tool_error, _unwrap_codex_tool_output
from tracefold.aggregator import apply_semantic_overlay, build_baseline_hierarchy, determine_depth, validate_hierarchy
from scripts.build_report import build_bundle, render_html


class TestAgentTraceViz(unittest.TestCase):
    def test_compound_shell_splitting(self) -> None:
        ops = extract_atomic_ops(
            "sp_0001", "exec",
            "cd /repo && rg foo src/ && sed -i 's/a/b/g' src/x.py && pytest tests/",
            4000.0,
        )
        self.assertEqual(len(ops), 3)
        self.assertEqual([o["category"] for o in ops], ["explore", "edit", "verify"])
        self.assertAlmostEqual(sum(o["estimated_duration_ms"] for o in ops), 4000.0, delta=0.5)

    def test_codex_js_exec_nested_braces_and_apply_patch(self) -> None:
        js_block = (
            'const r1 = await tools.exec_command({cmd:"awk \'{print $1}\' /tmp/a.log && cat ${HOME}/b.txt"});\n'
            'const r2 = await tools.apply_patch({patch:"*** Begin Patch\\n*** Update File: foo.py\\n*** End Patch"});\n'
            'const r3 = await tools.apply_patch({patch:"*** Begin Patch\\n*** Update File: bar.py\\n*** End Patch"});\n'
            'const r4 = await tools.write_stdin({session_id:1234,chars:"",yield_time_ms:5000});'
        )
        ops = extract_atomic_ops("sp_0002", "exec", js_block, 6000.0)
        # awk + cat + foo.py + bar.py + wait_stdin = 5 (no N^2 duplication!)
        self.assertEqual(len(ops), 5)
        self.assertEqual(ops[0]["verb"], "awk")
        self.assertEqual(ops[1]["verb"], "cat")
        self.assertEqual(ops[2]["target"], "foo.py")
        self.assertEqual(ops[3]["target"], "bar.py")
        self.assertEqual(ops[4]["category"], "wait")

    def test_codex_output_unwrap_and_exit_code_error_detection(self) -> None:
        raw = json.dumps([
            {"type": "input_text", "text": "Script completed\nWall time 1.1s"},
            {"type": "input_text", "text": json.dumps({"chunk_id": "abc", "wall_time_seconds": 0.9, "exit_code": 12, "output": "latex failed"})},
        ])
        text, exit_code = _unwrap_codex_tool_output(raw)
        self.assertEqual(exit_code, 12)
        self.assertIn("latex failed", text)
        self.assertTrue(_detect_tool_error(text, exit_code=exit_code))
        self.assertFalse(_detect_tool_error("all good", exit_code=0))

    def test_recursive_truncate_value(self) -> None:
        big = {"file": "a" * 5000, "nested": ["b" * 5000]}
        res = truncate_value(big, max_chars=400)
        self.assertLess(len(res["file"]), 500)
        self.assertLess(len(res["nested"][0]), 500)

    def test_10x_depth_rule_and_large_scale_4_level(self) -> None:
        self.assertEqual(determine_depth(50), 3)
        self.assertEqual(determine_depth(1000), 3)
        self.assertEqual(determine_depth(1001), 4)
        self.assertEqual(determine_depth(5000), 4)
        # Synthesize 1200 spans to verify 4-level auto-aggregation & validator
        spans = [
            {
                "span_id": f"sp_{i:04d}",
                "seq": i,
                "turn_index": i // 5,
                "kind": "tool" if i % 10 != 0 else "user",
                "openinference_kind": "TOOL" if i % 10 != 0 else "USER",
                "name": "exec" if i % 10 != 0 else "user_message",
                "duration_ms": 100.0,
                "offset_ms": float(i * 100),
                "status": "ok",
                "summary": f"step {i}",
                "atomic_ops": [],
            }
            for i in range(1200)
        ]
        doc = {"meta": {"trace_id": "big", "title": "big", "harness": "hy", "duration_ms": 120000}, "spans": spans}
        doc["hierarchy"] = build_baseline_hierarchy(doc)
        self.assertEqual(doc["hierarchy"]["depth"], 4)
        errors, _ = validate_hierarchy(doc)
        self.assertEqual(errors, [])

    def test_hy_generic_adapter_otel_tokens_and_reasoning(self) -> None:
        sample = [
            {"role": "user", "content": "排查构建超时问题", "timestamp": "2026-11-23T00:00:00Z"},
            {"role": "reasoning", "content": "先检查 Makefile", "timestamp": "2026-11-23T00:00:01Z", "attributes": {"gen_ai.usage.input_tokens": 500, "gen_ai.usage.output_tokens": 200}},
            {"role": "tool", "name": "bash", "input": "ls -la && cat Makefile", "output": "ok", "timestamp": "2026-11-23T00:00:02Z", "duration_ms": 1200},
            {"role": "assistant", "content": "已修复超时并验证通过", "timestamp": "2026-11-23T00:00:05Z"},
        ]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as tf:
            for row in sample:
                tf.write(json.dumps(row, ensure_ascii=False) + "\n")
            path = tf.name
        try:
            self.assertEqual(detect_harness(path), "hy")
            doc = load_trace(path, title="HY 测试", scenario="fault_reproduction")
            self.assertEqual(doc["meta"]["usage"]["total_tokens"], 700)
            doc["hierarchy"] = build_baseline_hierarchy(doc)
            errors, _ = validate_hierarchy(doc)
            self.assertEqual(errors, [])
            # Ensure reasoning span is preserved in semantic refs
            all_refs = [r for n in doc["hierarchy"]["nodes"] if n["level"] == 3 for r in n["span_refs"]]
            self.assertIn("sp_0001", all_refs)
        finally:
            os.unlink(path)

    def test_semantic_overlay_validation_rejects_orphans_long_titles_and_unknown_refs(self) -> None:
        doc = {
            "meta": {"trace_id": "t1", "title": "t1", "harness": "hy", "duration_ms": 1000},
            "spans": [{"span_id": "sp_0000", "seq": 0, "kind": "user", "name": "user_message", "duration_ms": 1000, "offset_ms": 0, "status": "ok", "atomic_ops": []}],
            "hierarchy": {},
        }
        # Unknown span_ref must raise
        bad_ref = {
            "depth": 3,
            "nodes": [
                {"node_id": "L1_0", "level": 1, "parent_id": None, "title": "阶段一", "summary": "s"},
                {"node_id": "L2_0", "level": 2, "parent_id": "L1_0", "title": "任务一", "summary": "s"},
                {"node_id": "L3_0", "level": 3, "parent_id": "L2_0", "title": "意图一", "summary": "s", "span_refs": ["sp_9999"]},
            ],
        }
        with self.assertRaises(ValueError):
            apply_semantic_overlay(dict(doc), bad_ref)

        # Title > 20 chars must raise
        long_title = {
            "depth": 3,
            "nodes": [
                {"node_id": "L1_0", "level": 1, "parent_id": None, "title": "这是一个绝对超过二十个字的超级长标题测试案例", "summary": "s"},
                {"node_id": "L2_0", "level": 2, "parent_id": "L1_0", "title": "任务一", "summary": "s"},
                {"node_id": "L3_0", "level": 3, "parent_id": "L2_0", "title": "意图一", "summary": "s", "span_refs": ["sp_0000"]},
            ],
        }
        with self.assertRaises(ValueError):
            apply_semantic_overlay(dict(doc), long_title)

        # Orphan non-L1 node must raise
        orphan = {
            "depth": 3,
            "nodes": [
                {"node_id": "L1_0", "level": 1, "parent_id": None, "title": "阶段一", "summary": "s"},
                {"node_id": "L2_0", "level": 2, "parent_id": None, "title": "孤儿任务", "summary": "s"},
                {"node_id": "L3_0", "level": 3, "parent_id": "L2_0", "title": "意图一", "summary": "s", "span_refs": ["sp_0000"]},
            ],
        }
        with self.assertRaises(ValueError):
            apply_semantic_overlay(dict(doc), orphan)


if __name__ == "__main__":
    unittest.main()
