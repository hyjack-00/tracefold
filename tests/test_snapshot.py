"""Tests for the embedded offline snapshot and its auto-refresh logic."""
from __future__ import annotations

import html as html_lib
import json
import re
import tempfile
import unittest
from pathlib import Path

import server


def make_doc(trace_id: str, title: str) -> dict:
    return {
        "meta": {
            "trace_id": trace_id,
            "title": title,
            "harness": "hy",
            "scenario": "general",
            "duration_ms": 1000,
        },
        "spans": [
            {
                "span_id": "sp_0000",
                "seq": 0,
                "kind": "user",
                "name": "user_message",
                "duration_ms": 1000,
                "offset_ms": 0,
                "status": "ok",
                "summary": "hello",
                "atomic_ops": [],
            }
        ],
        "hierarchy": {
            "depth": 3,
            "nodes": [
                {"node_id": "L1_0", "level": 1, "parent_id": None, "title": "阶段一", "summary": "s", "children_ids": ["L2_0"], "span_refs": []},
                {"node_id": "L2_0", "level": 2, "parent_id": "L1_0", "title": "任务一", "summary": "s", "children_ids": ["L3_0"], "span_refs": []},
                {"node_id": "L3_0", "level": 3, "parent_id": "L2_0", "title": "意图一", "summary": "s", "span_refs": ["sp_0000"]},
            ],
        },
    }


def write_trace(root: Path, rel: str, doc: dict, title: str | None = None) -> None:
    trace_dir = root / rel
    (trace_dir / "aggregated").mkdir(parents=True, exist_ok=True)
    (trace_dir / "aggregated" / "trace.json").write_text(
        json.dumps(doc, ensure_ascii=False), encoding="utf-8"
    )
    manifest = {"title": title or doc["meta"]["title"], "harness": "hy", "scenario": "general"}
    (trace_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )


def extract_embedded_payload(html: str) -> dict:
    match = re.search(
        r'<script id="trace-data" type="application/json">(.*?)</script>',
        html,
        re.S,
    )
    assert match, "embedded trace payload not found"
    text = match.group(1).replace("<\\/", "</")
    return json.loads(text)


def extract_split_payloads(html: str) -> dict:
    docs = {}
    for match in re.finditer(
        r'<script class="trace-payload" type="application/json" data-tid="([^"]+)">(.*?)</script>',
        html,
        re.S,
    ):
        tid = html_lib.unescape(match.group(1))
        docs[tid] = json.loads(match.group(2).replace("<\\/", "</"))
    return docs


class TestSnapshot(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.store = self.tmp / "store"
        self.store.mkdir()
        self.examples = self.tmp / "examples" / "bundle.json"
        self.examples.parent.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_scan_inventory_groups_root_and_folders(self) -> None:
        write_trace(self.store, "TRACE_alpha", make_doc("alpha", "Alpha"))
        write_trace(self.store, "cases/TRACE_beta", make_doc("beta", "Beta"))
        inventory = server.scan_inventory(self.store, self.examples)

        self.assertEqual([t["id"] for t in inventory["root_traces"]], ["store:TRACE_alpha"])
        self.assertEqual([f["name"] for f in inventory["folders"]], ["cases"])
        self.assertEqual([t["id"] for t in inventory["folders"][0]["traces"]], ["store:cases/TRACE_beta"])
        self.assertEqual(inventory["folders"][0]["traces"][0]["group"], "cases")
        self.assertEqual(inventory["folders"][0]["traces"][0]["title"], "Beta")

    def test_snapshot_bundle_embeds_inventory_index_and_examples(self) -> None:
        write_trace(self.store, "TRACE_alpha", make_doc("alpha", "Alpha"))
        write_trace(self.store, "cases/TRACE_beta", make_doc("beta", "Beta"))
        self.examples.write_text(
            json.dumps({"traces": [make_doc("example_trace", "Example")]}, ensure_ascii=False),
            encoding="utf-8",
        )

        bundle = server.build_snapshot_bundle(self.store, self.examples)
        self.assertEqual(bundle["mode"], "embedded")
        self.assertEqual(len(bundle["traces"]), 3)
        self.assertEqual(
            set(bundle["trace_index"]),
            {"store:TRACE_alpha", "store:cases/TRACE_beta", "example:0"},
        )
        self.assertEqual(bundle["errors"], {})
        self.assertEqual(bundle["inventory"]["examples"][0]["title"], "Example")

        html = server.render_snapshot_html(bundle)
        self.assertNotIn("__TRACE_DATA_JSON__", html)
        self.assertNotIn("__TRACE_PAYLOADS__", html)
        payload = extract_embedded_payload(html)
        self.assertEqual(payload["mode"], "embedded")
        self.assertEqual(payload["payload_mode"], "split")
        self.assertNotIn("traces", payload)
        self.assertEqual(payload["inventory"]["folders"][0]["name"], "cases")
        self.assertEqual(payload["trace_index"]["example:0"], 2)

        docs = extract_split_payloads(html)
        self.assertEqual(
            set(docs),
            {"store:TRACE_alpha", "store:cases/TRACE_beta", "example:0"},
        )
        self.assertEqual(docs["store:TRACE_alpha"]["meta"]["title"], "Alpha")
        self.assertEqual(docs["example:0"]["meta"]["title"], "Example")

    def test_broken_trace_is_kept_with_a_diagnostic_error(self) -> None:
        (self.store / "TRACE_broken").mkdir()
        write_trace(self.store, "TRACE_alpha", make_doc("alpha", "Alpha"))

        bundle = server.build_snapshot_bundle(self.store, self.examples)
        self.assertIn("store:TRACE_broken", bundle["errors"])
        self.assertEqual(len(bundle["traces"]), 2)
        broken_idx = bundle["trace_index"]["store:TRACE_broken"]
        self.assertEqual(bundle["traces"][broken_idx]["meta"]["title"], "broken")
        self.assertEqual(bundle["traces"][broken_idx]["spans"], [])

    def test_trace_layers_split_semantic_raw_and_tools(self) -> None:
        doc = make_doc("layers", "Layers")
        doc["spans"][0]["input"] = "hello"
        doc["spans"].append({
            "span_id": "sp_0001",
            "seq": 1,
            "turn_index": 1,
            "kind": "tool",
            "name": "exec",
            "duration_ms": 10.0,
            "offset_ms": 0.0,
            "status": "ok",
            "summary": "run test",
            "input": "pytest -q",
            "output": "2 passed",
            "atomic_ops": [{"op_id": "sp_0001#op0", "verb": "pytest", "target": "tests", "category": "verify", "command": "pytest -q", "estimated_duration_ms": 10.0}],
        })
        write_trace(self.store, "TRACE_layers", doc)

        semantic = server.load_trace_layer("store:TRACE_layers", "semantic", self.store, self.examples)
        self.assertEqual(semantic["span_count"], 2)
        self.assertEqual(semantic["spans"], [])
        self.assertEqual(semantic["meta"]["title"], "Layers")

        raw = server.load_trace_layer("store:TRACE_layers", "raw", self.store, self.examples)
        raw_tool = next(s for s in raw["spans"] if s["kind"] == "tool")
        raw_user = next(s for s in raw["spans"] if s["kind"] == "user")
        self.assertNotIn("input", raw_tool)
        self.assertNotIn("atomic_ops", raw_tool)
        self.assertIn("input", raw_user)
        self.assertEqual(raw_user["input"], doc["spans"][0]["input"])

        tools = server.load_trace_layer("store:TRACE_layers", "tools", self.store, self.examples)
        self.assertEqual(tools["tool_count"], 1)
        self.assertEqual(tools["tools"]["sp_0001"]["output"], "2 passed")
        self.assertEqual(len(tools["tools"]["sp_0001"]["atomic_ops"]), 1)

    def test_analyzer_survives_inventory_and_semantic_layer(self) -> None:
        doc = make_doc("analyzed", "Analyzed")
        doc["meta"]["model"] = "gpt-6-astra"
        analyzer = {"harness": "agy", "model": "gemini-4-neon", "label": "Gemini 4 Neon (Low)"}
        doc["meta"]["analyzer"] = analyzer
        write_trace(self.store, "TRACE_analyzed", doc)
        (self.store / "TRACE_analyzed" / "manifest.json").write_text(
            json.dumps({
                "title": "Analyzed",
                "harness": "codex",
                "model": "gpt-6-astra",
                "analyzer": analyzer,
                "scenario": "general",
                "span_count": 1,
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        inventory = server.scan_inventory(self.store, self.examples)
        item = inventory["root_traces"][0]
        self.assertEqual(item["analyzer"], analyzer)
        self.assertEqual(item["model"], "gpt-6-astra")

        semantic = server.load_trace_layer("store:TRACE_analyzed", "semantic", self.store, self.examples)
        self.assertEqual(semantic["meta"]["analyzer"], analyzer)
        self.assertEqual(semantic["meta"]["model"], "gpt-6-astra")

    def test_store_id_cannot_escape_trace_root(self) -> None:
        write_trace(self.store, "TRACE_alpha", make_doc("alpha", "Alpha"))
        with self.assertRaises(ValueError):
            server.load_trace_by_id("store:../../etc", self.store, self.examples)

    def test_snapshot_store_rebuilds_when_store_changes(self) -> None:
        write_trace(self.store, "TRACE_alpha", make_doc("alpha", "Alpha"))
        output = self.tmp / "out" / "report.html"
        snapshot = server.SnapshotStore(
            output_html=output,
            store_dir=self.store,
            examples_bundle=self.examples,
        )

        first = snapshot.ensure(force=True)
        self.assertEqual(first["trace_count"], 1)
        self.assertTrue(output.exists())
        cached = snapshot.ensure()
        self.assertEqual(cached["generated_at"], first["generated_at"])

        write_trace(self.store, "TRACE_gamma", make_doc("gamma", "Gamma"))
        refreshed = snapshot.ensure()
        self.assertEqual(refreshed["trace_count"], 2)
        self.assertNotEqual(refreshed["generated_at"], first["generated_at"])
        html = output.read_text(encoding="utf-8")
        self.assertIn("Gamma", html)

    def test_snapshot_output_inside_store_does_not_retrigger_rebuild(self) -> None:
        write_trace(self.store, "TRACE_alpha", make_doc("alpha", "Alpha"))
        output = self.store / "report.html"
        snapshot = server.SnapshotStore(
            output_html=output,
            store_dir=self.store,
            examples_bundle=self.examples,
        )
        first = snapshot.ensure(force=True)
        second = snapshot.ensure()
        self.assertEqual(second["generated_at"], first["generated_at"])


if __name__ == "__main__":
    unittest.main()
