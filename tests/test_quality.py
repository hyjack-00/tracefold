"""Tests for semantic quality gates (baseline vs meaningful aggregation)."""
from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from pathlib import Path

from tracefold.aggregator import (
    apply_semantic_overlay,
    build_baseline_hierarchy,
    build_empty_skeleton,
    check_semantic_quality,
    summarize_quality,
)

ROOT = Path(__file__).resolve().parents[1]


def make_tool_spans(count: int) -> list[dict]:
    spans = []
    for i in range(count):
        spans.append({
            "span_id": f"sp_{i:04d}",
            "seq": i,
            "turn_index": i // 4,
            "kind": "tool",
            "name": "exec",
            "duration_ms": 100.0,
            "offset_ms": float(i * 100),
            "status": "ok",
            "summary": f"python scripts/check_ops.py --case ops-nn-{i}",
            "atomic_ops": [{
                "op_id": f"sp_{i:04d}#op0",
                "verb": "python",
                "target": "scripts/check_ops.py",
                "category": "explore",
                "command": "python scripts/check_ops.py",
                "estimated_duration_ms": 100.0,
            }],
        })
    return spans


class TestSemanticQuality(unittest.TestCase):
    def test_baseline_is_rejected(self) -> None:
        doc = {
            "meta": {"title": "baseline"},
            "spans": make_tool_spans(30),
        }
        doc["hierarchy"] = build_baseline_hierarchy(doc)
        self.assertEqual(doc["hierarchy"]["provenance"], "baseline")

        result = check_semantic_quality(doc)
        self.assertEqual(result["verdict"], "baseline")
        self.assertTrue(result["errors"])
        self.assertGreater(result["stats"]["generic_title_count"], 0)
        self.assertGreater(result["stats"]["generic_outcome_count"], 0)

        summary = summarize_quality(result)
        self.assertEqual(summary["verdict"], "baseline")
        self.assertLessEqual(len(summary["samples"]), 5)

    def test_empty_skeleton_has_no_text_and_is_rejected(self) -> None:
        doc = {
            "meta": {"title": "skeleton"},
            "spans": make_tool_spans(12),
        }
        doc["hierarchy"] = build_empty_skeleton(doc)
        self.assertEqual(doc["hierarchy"]["provenance"], "skeleton")
        for node in doc["hierarchy"]["nodes"]:
            self.assertEqual(node["title"], "")
            self.assertEqual(node["summary"], "")
            self.assertEqual(node["outcome"], "")
            self.assertEqual(node["bullets"], [])
        result = check_semantic_quality(doc)
        self.assertEqual(result["verdict"], "baseline")
        self.assertTrue(any("skeleton" in e for e in result["errors"]))

    def test_hand_written_examples_are_semantic(self) -> None:
        bundle = json.loads((ROOT / "examples" / "bundle.json").read_text(encoding="utf-8"))
        for doc in bundle["traces"]:
            result = check_semantic_quality(doc)
            self.assertEqual(
                result["verdict"],
                "semantic",
                f"{doc['meta'].get('title')} failed: {(result['errors'] + result['warnings'])[:3]}",
            )

    def test_semantic_overlay_marks_provenance(self) -> None:
        doc = {
            "meta": {"title": "overlay"},
            "spans": make_tool_spans(1),
            "hierarchy": {},
        }
        overlay = {
            "depth": 3,
            "nodes": [
                {"node_id": "L1_0", "level": 1, "parent_id": None, "title": "复现精度故障", "summary": "在 ops-nn 仓库复现 bf16 精度偏差。", "outcome": "确认 3/3 用例失败。"},
                {"node_id": "L2_0", "level": 2, "parent_id": "L1_0", "title": "构造最小复现", "summary": "使用 pytest 运行 ops-nn 的 quant 用例。", "outcome": "拿到稳定失败日志。"},
                {"node_id": "L3_0", "level": 3, "parent_id": "L2_0", "title": "运行 quant 用例", "summary": "执行 pytest tests/test_quant.py -k bf16。", "outcome": "12 个用例中 3 个失败。", "span_refs": ["sp_0000"]},
            ],
        }
        merged = apply_semantic_overlay(doc, overlay)
        self.assertEqual(merged["hierarchy"]["provenance"], "semantic")
        self.assertEqual(check_semantic_quality(merged)["verdict"], "semantic")

    def test_empty_node_is_flagged(self) -> None:
        doc = {
            "meta": {"title": "empty"},
            "spans": make_tool_spans(1),
            "hierarchy": {
                "depth": 3,
                "nodes": [
                    {"node_id": "L1_0", "level": 1, "parent_id": None, "title": "复现精度故障", "summary": "在 ops-nn 仓库复现 bf16 精度偏差。", "outcome": "确认用例失败。", "children_ids": ["L2_0"]},
                    {"node_id": "L2_0", "level": 2, "parent_id": "L1_0", "title": "盘点可复现接口", "summary": "扫描 screening.json 并筛出 aclnn 接口。", "outcome": "接口已确认。", "children_ids": [], "span_refs": []},
                ],
            },
        }
        result = check_semantic_quality(doc)
        self.assertTrue(any("空节点" in e for e in result["errors"]))
        self.assertEqual(result["stats"]["empty_node_count"], 1)

    def test_generic_titles_and_count_outcomes_are_flagged(self) -> None:
        doc = {
            "meta": {"title": "bad"},
            "spans": make_tool_spans(1),
            "hierarchy": {
                "depth": 3,
                "nodes": [
                    {"node_id": "L1_0", "level": 1, "parent_id": None, "title": "阶段1·查看与定位", "summary": "查看与定·查看 file → 执行构建·执行 script", "outcome": "包含 2 个子项，总耗时 1.2s"},
                    {"node_id": "L2_0", "level": 2, "parent_id": "L1_0", "title": "查看与定·查看 file", "summary": "查看 file", "outcome": "完成 1 项查看与定位"},
                    {"node_id": "L3_0", "level": 3, "parent_id": "L2_0", "title": "任务执行", "summary": "执行命令", "outcome": "完成 1 项操作", "span_refs": ["sp_0000"]},
                ],
            },
        }
        result = check_semantic_quality(doc)
        self.assertEqual(result["verdict"], "baseline")
        self.assertTrue(any("分类/阶段占位" in e for e in result["errors"]))
        self.assertTrue(any("计数/耗时占位" in e for e in result["errors"]))


if __name__ == "__main__":
    unittest.main()
