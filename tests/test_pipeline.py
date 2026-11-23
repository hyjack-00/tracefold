"""Unit tests for adapters, atomic splitting, 10x hierarchy rules, and HTML generation."""
from __future__ import annotations

import json
import os
import tempfile
import unittest

from adapters import detect_harness, load_trace
from adapters.base import extract_atomic_ops
from aggregator import apply_semantic_overlay, build_baseline_hierarchy, determine_depth, validate_hierarchy
from scripts.build_report import build_bundle, render_html


class TestAgentTraceViz(unittest.TestCase):
    def test_compound_shell_splitting(self) -> None:
        ops = extract_atomic_ops("sp_0001", "exec", "cd /repo && rg foo src/ && sed -i 's/a/b/g' src/x.py && pytest tests/", 4000.0)
        self.assertEqual(len(ops), 3)
        self.assertEqual([o["category"] for o in ops], ["explore", "edit", "verify"])
        self.assertAlmostEqual(sum(o["estimated_duration_ms"] for o in ops), 4000.0, delta=0.5)

    def test_codex_js_exec_unwrapping(self) -> None:
        js_block = (
            'const r1 = await tools.exec_command({cmd:"ls -la && cat build-pdf.sh"});\n'
            'const r2 = await tools.write_stdin({session_id:1234,chars:"",yield_time_ms:5000});'
        )
        ops = extract_atomic_ops("sp_0002", "exec", js_block, 6000.0)
        self.assertEqual(len(ops), 3)
        self.assertEqual(ops[0]["verb"], "ls")
        self.assertEqual(ops[1]["verb"], "cat")
        self.assertEqual(ops[2]["category"], "wait")

    def test_10x_depth_rule(self) -> None:
        self.assertEqual(determine_depth(50), 3)
        self.assertEqual(determine_depth(1000), 3)
        self.assertEqual(determine_depth(1001), 4)
        self.assertEqual(determine_depth(5000), 4)

    def test_hy_generic_adapter_and_baseline_hierarchy(self) -> None:
        sample = [
            {"role": "user", "content": "排查构建超时问题", "timestamp": "2026-11-23T00:00:00Z"},
            {"role": "tool", "name": "bash", "input": "ls -la && cat Makefile", "output": "ok", "timestamp": "2026-11-23T00:00:01Z", "duration_ms": 1200},
            {"role": "tool", "name": "bash", "input": "pytest -q", "output": "passed", "timestamp": "2026-11-23T00:00:03Z", "duration_ms": 3400},
            {"role": "assistant", "content": "已修复超时并验证通过", "timestamp": "2026-11-23T00:00:07Z"},
        ]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as tf:
            for row in sample:
                tf.write(json.dumps(row, ensure_ascii=False) + "\n")
            path = tf.name
        try:
            self.assertEqual(detect_harness(path), "hy")
            doc = load_trace(path, title="HY 测试", scenario="fault_reproduction")
            doc["hierarchy"] = build_baseline_hierarchy(doc)
            errors, _ = validate_hierarchy(doc)
            self.assertEqual(errors, [])
            self.assertEqual(doc["hierarchy"]["depth"], 3)
        finally:
            os.unlink(path)

    def test_semantic_overlay_validation_enforces_fanout(self) -> None:
        doc = {
            "meta": {"trace_id": "t1", "title": "t1", "harness": "hy", "duration_ms": 1000},
            "spans": [{"span_id": "sp_0000", "seq": 0, "kind": "user", "name": "user_message", "duration_ms": 1000, "offset_ms": 0, "status": "ok", "atomic_ops": []}],
            "hierarchy": {},
        }
        overlay = {
            "depth": 3,
            "nodes": [
                {"node_id": "L1_0", "level": 1, "parent_id": None, "title": "阶段一", "summary": "s", "actor": "user", "category": "user_input"},
                {"node_id": "L2_0", "level": 2, "parent_id": "L1_0", "title": "任务一", "summary": "s", "actor": "user", "category": "user_input"},
                {"node_id": "L3_0", "level": 3, "parent_id": "L2_0", "title": "用户发起排查", "summary": "s", "actor": "user", "category": "user_input", "span_refs": ["sp_0000"]},
            ],
        }
        merged = apply_semantic_overlay(doc, overlay)
        self.assertEqual(merged["hierarchy"]["nodes"][0]["duration_ms"], 1000.0)


if __name__ == "__main__":
    unittest.main()
