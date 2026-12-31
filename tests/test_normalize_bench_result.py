from __future__ import annotations

import importlib.util
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "plugins/pypto-user/skills/vllm-bench-perf/scripts/normalize_bench_result.py"
)
SPEC = importlib.util.spec_from_file_location("normalize_bench_result", SCRIPT)
assert SPEC and SPEC.loader
normalize_bench_result = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(normalize_bench_result)


def result(
    *,
    case: str = "short",
    concurrency: int = 1,
    prompt: int = 128,
    output: int = 64,
    value: float = 100.0,
) -> dict:
    return {
        "case_id": case,
        "concurrency": concurrency,
        "engine": "vllm-ascend",
        "engine_version": "v0.30.0",
        "warmup_requests": 0,
        "input_lens": [prompt, prompt],
        "output_lens": [output, output],
        "completed": 2,
        "failed": 0,
        "ttfts": [0.010, 0.020],
        "tpots": [0.003, 0.004],
        "output_throughput": value,
        "workload_sha256": "a" * 64,
        "identity": {"spec_sha256": "b" * 64},
    }


class NormalizeBenchResultTests(unittest.TestCase):
    def test_aligns_schema_and_merges_rounds_and_points(self) -> None:
        normalized = normalize_bench_result.normalize(
            [result(), result(), result(case="long", concurrency=4, prompt=512)]
        )
        self.assertFalse(normalized["profiling_enabled"])
        self.assertEqual(
            {case["id"] for case in normalized["cases"]}, {"short", "long"}
        )
        short = next(case for case in normalized["cases"] if case["id"] == "short")
        self.assertEqual(short["concurrency"], 1)
        self.assertEqual(len(short["rounds"]), 2)
        self.assertAlmostEqual(short["rounds"][0]["ttft"]["p95"], 19.5)

    def test_accepts_explicit_summary_metrics(self) -> None:
        value = result()
        value.pop("ttfts")
        value.pop("tpots")
        value.update(
            {
                "p50_ttft_ms": 15.0,
                "p95_ttft_ms": 19.5,
                "p50_tpot_ms": 3.5,
                "p95_tpot_ms": 3.95,
            }
        )
        normalized = normalize_bench_result.normalize(value)
        self.assertEqual(
            normalized["cases"][0]["rounds"][0]["tpot"],
            {"p50": 3.5, "p95": 3.95},
        )

    def test_accepts_numeric_workload_metadata_written_as_strings(self) -> None:
        value = result()
        value["concurrency"] = "4"
        value["prompt_tokens"] = "128"
        value["output_tokens"] = "64"
        value["warmup_requests"] = "2"
        normalized = normalize_bench_result.normalize(value)
        case = normalized["cases"][0]
        self.assertEqual(case["concurrency"], 4)
        self.assertEqual(case["rounds"][0]["warmup_requests"], 2)

    def test_derives_failed_count_from_num_prompts(self) -> None:
        value = result()
        del value["failed"]
        value["num_prompts"] = 2
        normalized = normalize_bench_result.normalize(value)
        self.assertEqual(normalized["cases"][0]["rounds"][0]["failed_requests"], 0)

        inconsistent = result()
        inconsistent["num_prompts"] = 3
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(inconsistent)

    def test_rejects_failure_missing_metric_and_nonfinite(self) -> None:
        failed = result()
        failed["failed"] = 1
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(failed)

        failed_by_status = result()
        failed_by_status["failed_by_status"] = {"503": 1}
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(failed_by_status)

        missing = result()
        del missing["output_throughput"]
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(missing)

        nan_value = result()
        nan_value["output_throughput"] = math.nan
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(nan_value)

    def test_rejects_variable_lengths_without_override(self) -> None:
        value = result()
        value["input_lens"] = [128, 256]
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(value)

    def test_rejects_missing_workload_metadata(self) -> None:
        value = result()
        del value["case_id"]
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(value)

        value = result()
        del value["concurrency"]
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(value)

        value = result()
        del value["warmup_requests"]
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(value)

        value = result()
        del value["engine_version"]
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize(value)

    def test_rejects_inconsistent_engine_identity(self) -> None:
        other_engine = result()
        other_engine["engine"] = "other-engine"
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize([result(), other_engine])

        other_version = result()
        other_version["engine_version"] = "v0.31.0"
        with self.assertRaises(normalize_bench_result.NormalizationError):
            normalize_bench_result.normalize([result(), other_version])

    def test_rejects_output_path_that_is_an_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "result.json"
            input_path.write_text(json.dumps(result()), encoding="utf-8")
            self.assertEqual(
                normalize_bench_result.main(
                    ["--input", str(input_path), "--output", str(input_path)]
                ),
                2,
            )


if __name__ == "__main__":
    unittest.main()
