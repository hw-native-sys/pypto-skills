from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True


ROOT = Path(__file__).resolve().parents[1]


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


TRACE_TOOLS = load(
    "trace_tools",
    ROOT / "plugins/pypto-user/skills/serving-e2e-profiling/scripts/trace_tools.py",
)
RENDER = load(
    "render_serving_strace",
    ROOT
    / "plugins/pypto-user/skills/serving-e2e-profiling"
    / "scripts/render_serving_strace.py",
)


class TraceScriptTests(unittest.TestCase):
    def test_complete_events_merges_balanced_spans_and_rejects_missing_rank(
        self,
    ) -> None:
        events = TRACE_TOOLS.complete_events(
            [
                {
                    "name": "run",
                    "cat": "runtime",
                    "ph": "B",
                    "ts": 1,
                    "pid": 1,
                    "tid": 2,
                },
                {
                    "name": "run",
                    "cat": "runtime",
                    "ph": "E",
                    "ts": 4,
                    "pid": 1,
                    "tid": 2,
                },
            ]
        )
        self.assertEqual(events[0]["ph"], "X")
        self.assertEqual(events[0]["dur"], 3)
        with self.assertRaises(ValueError):
            TRACE_TOOLS.complete_events(
                [{"name": "run", "ph": "B", "ts": 1, "pid": 1, "tid": 2}]
            )

    def test_render_requires_rank_mapping_evidence_and_preserves_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            serving = root / "serving.json"
            native = root / "native.json"
            evidence = root / "rank-map.txt"
            manifest = root / "manifest.json"
            serving.write_text(
                json.dumps(
                    {
                        "traceEvents": [
                            {
                                "name": "request",
                                "cat": "request",
                                "ph": "X",
                                "ts": 10,
                                "dur": 10,
                                "pid": 10,
                                "tid": 10,
                                "args": {
                                    "request_id": "r",
                                    "batch_id": "b",
                                    "invocation_id": "i",
                                },
                            }
                        ]
                    }
                )
            )
            native.write_text(
                json.dumps(
                    {
                        "traceEvents": [
                            {
                                "name": "runner_run",
                                "cat": "runtime",
                                "ph": "X",
                                "ts": 12,
                                "dur": 3,
                                "pid": 20,
                                "tid": 21,
                                "args": {"inv": "i", "hid": "h"},
                            }
                        ]
                    }
                )
            )
            evidence.write_text("rank map evidence\n")
            manifest.write_text(
                json.dumps(
                    {
                        "target_clock_domain": "host_monotonic",
                        "identity": {"run": "test"},
                        "sources": [
                            {
                                "path": "serving.json",
                                "format": "chrome",
                                "role": "serving",
                                "clock_domain": "host_monotonic",
                            },
                            {
                                "path": "native.json",
                                "format": "chrome",
                                "role": "native",
                                "clock_domain": "host_monotonic",
                            },
                        ],
                        "rank_map": [{"pid": 20, "rank": 0, "device_id": 0}],
                        "rank_mapping_evidence": "rank-map.txt",
                    }
                )
            )
            rendered = RENDER.render(manifest)
            self.assertEqual(rendered["metadata"]["expected_ranks"], [0])
            self.assertFalse(rendered["metadata"]["device_timing_available"])
            with self.assertRaises(ValueError):
                bad = json.loads(manifest.read_text())
                bad["rank_map"] = []
                manifest.write_text(json.dumps(bad))
                RENDER.render(manifest)


if __name__ == "__main__":
    unittest.main()
