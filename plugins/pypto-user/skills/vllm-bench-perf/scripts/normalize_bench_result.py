#!/usr/bin/env python3
"""Normalize ``vllm bench serve --save-result`` JSON into performance evidence.

The converter deliberately accepts only evidence that can be mapped to the
serving-blueprint performance contract.  It never fills a missing measurement
with zero and never silently drops a failed request.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Iterable


HEX64 = re.compile(r"^[0-9a-f]{64}$")
MISSING = object()
NO_DEFAULT = object()


class NormalizationError(ValueError):
    """Raised when source evidence cannot be normalized without guessing."""


def _finite(value: Any, label: str) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        raise NormalizationError(f"{label}: non-finite number")
    if isinstance(value, list):
        return [_finite(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        return {key: _finite(item, f"{label}.{key}") for key, item in value.items()}
    return value


def _number(value: Any, label: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise NormalizationError(f"{label}: expected a number")
    value = float(value)
    if not math.isfinite(value) or (positive and value <= 0):
        raise NormalizationError(f"{label}: expected a finite positive number")
    return value


def _integer(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise NormalizationError(f"{label}: expected an integer >= {minimum}")
    return value


def _metadata_integer(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        value = int(value)
    return _integer(value, label, minimum=minimum)


def _lookup(record: dict[str, Any], names: Iterable[str], default: Any = NO_DEFAULT) -> Any:
    """Look through common vLLM result/config namespaces without fuzzy matching."""
    namespaces: list[dict[str, Any]] = [record]
    for key in ("metadata", "args", "config", "workload", "request_config"):
        value = record.get(key)
        if isinstance(value, dict):
            namespaces.append(value)
    for name in names:
        for namespace in namespaces:
            if name in namespace:
                return namespace[name]
    if default is not NO_DEFAULT:
        return default
    raise NormalizationError(f"missing required field: {next(iter(names))}")


def _percentile(values: list[float], fraction: float, label: str) -> float:
    if not values:
        raise NormalizationError(f"{label}: no samples")
    ordered = sorted(_number(value, label, positive=True) for value in values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _sample_values(record: dict[str, Any], names: tuple[str, ...], label: str) -> list[float] | None:
    value = _lookup(record, names, default=MISSING)
    if value is MISSING:
        return None
    if not isinstance(value, list) or not value:
        raise NormalizationError(f"{label}: expected a non-empty numeric array")
    return [_number(item, f"{label}[{index}]", positive=True) for index, item in enumerate(value)]


def _latency(record: dict[str, Any], metric: str) -> dict[str, float]:
    """Read p50/p95 values, or calculate them from detailed second-based arrays."""
    nested = _lookup(record, (metric,), default=MISSING)
    if isinstance(nested, dict):
        p50 = nested.get("p50", nested.get("median"))
        p95 = nested.get("p95")
        if p50 is not None and p95 is not None:
            return {"p50": _number(p50, f"{metric}.p50", positive=True),
                    "p95": _number(p95, f"{metric}.p95", positive=True)}
    p50 = _lookup(record, (f"p50_{metric}_ms", f"median_{metric}_ms", f"{metric}_p50_ms"), default=MISSING)
    p95 = _lookup(record, (f"p95_{metric}_ms", f"{metric}_p95_ms"), default=MISSING)
    if p50 is not MISSING and p95 is not MISSING:
        return {"p50": _number(p50, f"{metric}.p50", positive=True),
                "p95": _number(p95, f"{metric}.p95", positive=True)}
    # vLLM detailed latency arrays are seconds.  Accept explicit millisecond
    # arrays too, but do not infer TPOT from ITL: the definitions differ.
    arrays = {
        "ttft": ("ttfts", "ttft_ms"),
        "tpot": ("tpots", "tpot_ms"),
    }
    values = _sample_values(record, arrays[metric], metric)
    if values is None:
        raise NormalizationError(f"{metric}: p50/p95 or detailed samples are required")
    source_name = next((name for name in arrays[metric] if _lookup(record, (name,), default=MISSING) is not MISSING), "")
    if source_name.endswith("s") and source_name not in ("tpot_ms", "ttft_ms"):
        values = [value * 1000 for value in values]
    return {"p50": _percentile(values, 0.50, f"{metric}.samples"),
            "p95": _percentile(values, 0.95, f"{metric}.samples")}


def _point_metadata(record: dict[str, Any], overrides: dict[str, Any]) -> tuple[str, int, int, int, int]:
    case_id = overrides.get("case_id", _lookup(record, ("case_id",), default=MISSING))
    if case_id is MISSING:
        raise NormalizationError("case_id is required; pass --case-id or save it as metadata")
    if not isinstance(case_id, str) or not case_id.strip():
        raise NormalizationError("case id must be a non-empty string")
    concurrency = overrides.get("concurrency", _lookup(record, ("concurrency",), default=MISSING))
    if concurrency is MISSING:
        raise NormalizationError("concurrency is required; pass --concurrency or save it as metadata")
    prompt = overrides.get("prompt_tokens", _lookup(record, ("prompt_tokens", "input_tokens", "input_len", "random_input_len"), default=MISSING))
    output = overrides.get("output_tokens", _lookup(record, ("output_tokens", "output_len", "random_output_len", "max_output_len"), default=MISSING))
    if prompt is MISSING:
        lengths = _lookup(record, ("input_lens",), default=MISSING)
        prompt = lengths[0] if isinstance(lengths, list) and lengths and len(set(lengths)) == 1 else MISSING
    if output is MISSING:
        lengths = _lookup(record, ("output_lens",), default=MISSING)
        output = lengths[0] if isinstance(lengths, list) and lengths and len(set(lengths)) == 1 else MISSING
    if prompt is MISSING or output is MISSING:
        raise NormalizationError("prompt_tokens and output_tokens are required; pass explicit overrides for variable lengths")
    return (
        case_id.strip(),
        _metadata_integer(concurrency, "concurrency", minimum=1),
        _metadata_integer(prompt, "prompt_tokens", minimum=1),
        _metadata_integer(output, "output_tokens", minimum=1),
        _metadata_integer(
            overrides.get("warmup_requests", _lookup(record, ("warmup_requests",), default=MISSING)),
            "warmup_requests",
        ),
    )


def _round(record: dict[str, Any], overrides: dict[str, Any]) -> tuple[tuple[str, int, int, int], dict[str, Any]]:
    if not isinstance(record, dict):
        raise NormalizationError("each benchmark round must be a JSON object")
    _finite(record, "input")
    completed = _lookup(record, ("successful_requests", "completed", "success_count"), default=MISSING)
    failed = _lookup(record, ("failed_requests", "failed", "failure_count"), default=MISSING)
    total = _lookup(record, ("num_prompts",), default=MISSING)
    if completed is MISSING:
        raise NormalizationError("successful/completed request count is required")
    completed = _integer(completed, "successful_requests", minimum=1)
    if failed is MISSING:
        if total is MISSING:
            raise NormalizationError(
                "failed request count or num_prompts is required"
            )
        total = _integer(total, "num_prompts", minimum=completed)
        failed = total - completed
    else:
        failed = _integer(failed, "failed_requests", minimum=0)
        if total is not MISSING:
            total = _integer(total, "num_prompts", minimum=completed)
            if total != completed + failed:
                raise NormalizationError(
                    "num_prompts must equal successful and failed request counts"
                )
    errors = _lookup(record, ("errors", "failures"), default=[])
    failed_by_status = _lookup(record, ("failed_by_status",), default={})
    if not isinstance(failed_by_status, dict):
        raise NormalizationError("failed_by_status must be an object when present")
    if failed or failed_by_status or (
        isinstance(errors, list)
        and any(error not in (None, "", False) for error in errors)
    ):
        raise NormalizationError("benchmark contains failed requests; refusing to normalize")
    if not isinstance(errors, list):
        raise NormalizationError("errors must be an array when present")
    for field in ("input_lens", "output_lens", "ttfts", "tpots"):
        values = _lookup(record, (field,), default=MISSING)
        if values is not MISSING and (not isinstance(values, list) or len(values) != completed):
            raise NormalizationError(f"{field}: sample count does not match successful_requests")
    case_id, concurrency, prompt, output, warmup = _point_metadata(record, overrides)
    result = {
        "successful_requests": completed,
        "failed_requests": failed,
        "warmup_requests": warmup,
        "ttft": _latency(record, "ttft"),
        "tpot": _latency(record, "tpot"),
        "output_tokens_per_s": _number(
            _lookup(record, ("output_tokens_per_s", "output_throughput", "output_token_throughput")),
            "output_tokens_per_s",
            positive=True,
        ),
    }
    return (case_id, concurrency, prompt, output), result


def _records(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        records: list[dict[str, Any]] = []
        for item in payload:
            records.extend(_records(item))
        return records
    if not isinstance(payload, dict):
        raise NormalizationError("input JSON must be an object or array")
    if isinstance(payload.get("rounds"), list):
        base = {key: value for key, value in payload.items() if key != "rounds"}
        return [{**base, **round} if isinstance(round, dict) else round for round in payload["rounds"]]
    for key in ("results", "runs", "records"):
        if isinstance(payload.get(key), list):
            inherited = {
                key: value
                for key, value in payload.items()
                if key not in {"results", "runs", "records"}
            }
            records = _records(payload[key])
            return [
                {**inherited, **record}
                if isinstance(record, dict)
                else record
                for record in records
            ]
    return [payload]


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not HEX64.fullmatch(value):
        raise NormalizationError(f"{label}: expected a lowercase SHA-256 digest")
    return value


def normalize(
    payload: Any,
    *,
    engine: str | None = None,
    engine_version: str | None = None,
    workload_sha256: str | None = None,
    spec_sha256: str | None = None,
    package_sha256: str | None = None,
    pypto_revision: str | None = None,
    case_id: str | None = None,
    concurrency: int | None = None,
    prompt_tokens: int | None = None,
    output_tokens: int | None = None,
    warmup_requests: int | None = None,
) -> dict[str, Any]:
    records = _records(payload)
    if not records:
        raise NormalizationError("no benchmark rounds found")
    overrides = {
        key: value for key, value in {
            "case_id": case_id,
            "concurrency": concurrency,
            "prompt_tokens": prompt_tokens,
            "output_tokens": output_tokens,
            "warmup_requests": warmup_requests,
        }.items() if value is not None
    }
    normalized: dict[tuple[str, int, int, int], list[dict[str, Any]]] = {}
    source = records[0]
    workload_values = set()
    spec_values = set()
    engine_values: set[str] = set()
    version_values: set[str] = set()
    missing_engine = False
    missing_version = False
    for record in records:
        profiling = _lookup(record, ("profiling_enabled", "profile"), default=False)
        if profiling not in (False, "false", "False", "0", "no"):
            raise NormalizationError("profiling-enabled results cannot be used as a clean baseline")
        record_engine = _lookup(record, ("engine",), default=MISSING)
        if record_engine is MISSING:
            missing_engine = True
        elif not isinstance(record_engine, str) or not record_engine.strip():
            raise NormalizationError("engine must be a non-empty string")
        else:
            engine_values.add(record_engine.strip())
        record_version = _lookup(record, ("engine_version", "vllm_version"), default=MISSING)
        if record_version is MISSING:
            missing_version = True
        elif not isinstance(record_version, str) or not record_version.strip():
            raise NormalizationError("engine_version must be a non-empty string")
        else:
            version_values.add(record_version.strip())
        workload_value = _lookup(record, ("workload_sha256",), default=MISSING)
        if workload_value is MISSING and isinstance(record.get("identity"), dict):
            workload_value = record["identity"].get("workload_sha256", MISSING)
        if workload_value is not MISSING:
            workload_values.add(workload_value)
        spec_value = _lookup(record, ("spec_sha256",), default=MISSING)
        identity = record.get("identity")
        if spec_value is MISSING and isinstance(identity, dict):
            spec_value = identity.get("spec_sha256", MISSING)
        if spec_value is not MISSING:
            spec_values.add(spec_value)
    if len(workload_values) > 1 or len(spec_values) > 1:
        raise NormalizationError("benchmark rounds disagree on workload or spec identity")
    if len(engine_values) > 1 or len(version_values) > 1:
        raise NormalizationError("benchmark rounds disagree on engine identity")
    if engine is None and missing_engine:
        raise NormalizationError("engine must be present in every benchmark round or passed as an override")
    if engine_version is None and missing_version:
        raise NormalizationError(
            "engine_version must be present in every benchmark round or passed as an override"
        )
    for record in records:
        key, round_ = _round(record, overrides)
        normalized.setdefault(key, []).append(round_)
    source_identity = source.get("identity") if isinstance(source.get("identity"), dict) else {}
    source_workload = _lookup(source, ("workload_sha256",), default=source_identity.get("workload_sha256", MISSING))
    source_spec = _lookup(source, ("spec_sha256",), default=source_identity.get("spec_sha256", MISSING))
    workload = _digest(workload_sha256 or source_workload, "workload_sha256")
    spec = _digest(spec_sha256 or source_spec, "identity.spec_sha256")
    if workload_values and workload not in workload_values:
        raise NormalizationError("workload_sha256 override differs from source evidence")
    if spec_values and spec not in spec_values:
        raise NormalizationError("identity.spec_sha256 override differs from source evidence")
    identity: dict[str, Any] = dict(source_identity)
    identity["spec_sha256"] = spec
    if package_sha256 is not None:
        identity["package_sha256"] = _digest(package_sha256, "identity.package_sha256")
    elif "package_sha256" in identity:
        identity["package_sha256"] = _digest(identity["package_sha256"], "identity.package_sha256")
    if pypto_revision is not None:
        identity["pypto_revision"] = pypto_revision
    output_cases = []
    for (name, size, prompt, output), rounds in sorted(normalized.items()):
        output_cases.append({
            "id": name,
            "concurrency": size,
            "prompt_tokens": prompt,
            "output_tokens": output,
            "rounds": rounds,
        })
    source_engine = engine if engine is not None else _lookup(source, ("engine",), default=MISSING)
    source_version = engine_version if engine_version is not None else _lookup(
        source, ("engine_version", "vllm_version"), default=MISSING
    )
    if not isinstance(source_engine, str) or not source_engine.strip():
        raise NormalizationError("engine is required; pass --engine or save it in the result")
    if not isinstance(source_version, str) or not source_version.strip():
        raise NormalizationError(
            "engine_version is required; pass --engine-version or save it in the result"
        )
    if engine_values and source_engine.strip() not in engine_values:
        raise NormalizationError("engine override differs from source evidence")
    if version_values and source_version.strip() not in version_values:
        raise NormalizationError("engine_version override differs from source evidence")
    return {
        "identity": identity,
        "engine": source_engine.strip(),
        "engine_version": source_version.strip(),
        "workload_sha256": workload,
        "profiling_enabled": False,
        "cases": output_cases,
    }


def _load(paths: list[Path]) -> Any:
    values: list[Any] = []
    for path in paths:
        try:
            values.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            raise NormalizationError(f"cannot read {path}: {exc}") from exc
    if len(values) == 1:
        return values[0]
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("positional", nargs="*", type=Path, help="optional INPUT... OUTPUT shorthand")
    parser.add_argument("--input", dest="inputs", action="append", default=[], type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--source-format", choices=("vllm",), default="vllm")
    parser.add_argument("--engine")
    parser.add_argument("--engine-version")
    parser.add_argument("--workload-sha256")
    parser.add_argument("--identity-spec-sha256", dest="spec_sha256")
    parser.add_argument("--package-sha256")
    parser.add_argument("--pypto-revision")
    parser.add_argument("--case-id")
    parser.add_argument("--concurrency", type=int)
    parser.add_argument("--prompt-tokens", type=int)
    parser.add_argument("--output-tokens", type=int)
    parser.add_argument("--warmup-requests", type=int)
    args = parser.parse_args(argv)
    if not args.inputs and args.positional:
        if len(args.positional) < 2:
            parser.error("provide INPUT OUTPUT when using positional arguments")
        args.inputs = args.positional[:-1]
    if args.output is None and args.positional:
        args.output = args.positional[-1]
    if not args.inputs or args.output is None:
        parser.error("--input and --output are required")
    output_path = args.output.resolve()
    if output_path in {path.resolve() for path in args.inputs}:
        print("normalize error: --output must not overwrite an input path", file=sys.stderr)
        return 2
    try:
        value = normalize(
            _load(args.inputs),
            engine=args.engine,
            engine_version=args.engine_version,
            workload_sha256=args.workload_sha256,
            spec_sha256=args.spec_sha256,
            package_sha256=args.package_sha256,
            pypto_revision=args.pypto_revision,
            case_id=args.case_id,
            concurrency=args.concurrency,
            prompt_tokens=args.prompt_tokens,
            output_tokens=args.output_tokens,
            warmup_requests=args.warmup_requests,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    except (OSError, NormalizationError, TypeError, KeyError) as exc:
        print(f"normalize error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
