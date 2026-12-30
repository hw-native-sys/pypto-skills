"""合并校准后的 Chrome/Host STRACE 采集结果并汇总区间覆盖。"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote


def number(value, label, *, nonnegative=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be finite")
    if nonnegative and value < 0:
        raise ValueError(f"{label} must be nonnegative")
    return value


def load_strace(path, *, host_only=False):
    """Read host-nanosecond records; explicitly count optional device exclusions."""
    events, skipped = [], 0
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            # A following logger prefix is not part of the preceding record.
            for piece in line.split("[STRACE]")[1:]:
                piece = piece.split("[", 1)[0]
                fields = {}
                for key, value in re.findall(r"([^\s=]+)=([^\s]+)", piece):
                    key, value = unquote(key), unquote(value)
                    if key in fields:
                        raise ValueError(f"Duplicate decoded STRACE attribute {key!r} in {path}")
                    fields[key] = value
                clock = fields.get("clk", "host")
                if clock == "dev" and host_only:
                    skipped += 1
                    continue
                if clock != "host":
                    raise ValueError("Device STRACE requires a version-specific clock adapter")
                required = ("pid", "tid", "name", "ts", "dur")
                if any(key not in fields for key in required):
                    raise ValueError(f"Malformed host STRACE in {path}")
                invocation = fields.get("inv")
                native_key = (f"{fields['pid']}:{invocation}:{fields.get('hid', '')}"
                              if invocation is not None else None)
                events.append({"name": fields["name"], "cat": "runtime", "ph": "X",
                               "pid": int(fields["pid"]), "tid": int(fields["tid"]),
                               "ts": int(fields["ts"]) / 1000,
                               "dur": int(fields["dur"]) / 1000,
                               "args": {**fields, "native_invocation_id": native_key,
                                        "invocation_id": native_key,
                                        "timing_scope": "host_runtime_including_device_wait"}})
    if not events:
        raise ValueError(f"No host STRACE spans in {path}")
    return events, {"host_records": len(events), "excluded_device_records": skipped,
                    "selection": "host-only" if host_only else "strict-host"}


def load_events(path, fmt):
    if fmt in ("strace", "strace-host"):
        return load_strace(path, host_only=fmt == "strace-host")[0]
    if fmt != "chrome":
        raise ValueError(f"Unsupported format: {fmt}")
    text = path.read_text(encoding="utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        value = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(value, dict):
        value = value["traceEvents"] if "traceEvents" in value else [value]
    if not isinstance(value, list) or not value:
        raise ValueError(f"Empty/unsupported Chrome capture: {path}")
    return value


def complete_events(events):
    """Convert balanced synchronous B/E events; preserve existing complete/flow events."""
    output, stacks = [], defaultdict(list)
    for raw in events:
        if not isinstance(raw, dict):
            raise ValueError("Each event must be an object")
        event = dict(raw)
        if event.get("ph") == "M":
            output.append(event)
            continue
        number(event.get("ts"), "timestamp")
        key = (event.get("pid"), event.get("tid"))
        if event.get("ph") == "B":
            stacks[key].append(event)
        elif event.get("ph") == "E":
            if not stacks[key]:
                raise ValueError("Unmatched end event; repair/extend the capture window")
            start = stacks[key].pop()
            duration = event["ts"] - start["ts"]
            number(duration, "B/E duration", nonnegative=True)
            output.append({**start, "ph": "X", "dur": duration,
                           "args": {**start.get("args", {}), **event.get("args", {})}})
        elif event.get("ph") == "X":
            number(event.get("dur"), "duration", nonnegative=True)
            output.append(event)
        elif event.get("ph") in ("i", "I", "s", "t", "f", "C"):
            output.append(event)
        else:
            raise ValueError(f"Unsupported phase {event.get('ph')}; normalize explicitly")
    if any(stacks.values()):
        raise ValueError("Unfinished begin event; flush/finish capture before analysis")
    return output


def merge(manifest_path):
    manifest_path = Path(manifest_path).resolve()
    spec = json.loads(manifest_path.read_text())
    if not spec.get("identity") or not spec.get("sources"):
        raise ValueError("Capture manifest requires identity and sources")
    target = spec["target_clock_domain"]
    events, sources, seen = [], [], set()
    for source in spec["sources"]:
        domain = source["clock_domain"]
        calibration = source.get("calibration", {})
        calibration_evidence = None
        scale, offset = 1.0, 0.0
        if domain != target or calibration:
            if not calibration.get("evidence"):
                raise ValueError(f"Uncalibrated clock {domain} -> {target}")
            scale = number(calibration["scale"], "clock scale")
            offset = number(calibration["offset_us"], "clock offset")
            if scale <= 0:
                raise ValueError("Clock scale must be positive")
            evidence_path = (manifest_path.parent / calibration["evidence"]).resolve()
            if not evidence_path.is_file():
                raise ValueError(f"Missing calibration evidence file: {evidence_path}")
            calibration_evidence = {"path": str(evidence_path),
                                    "sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest()}
        pattern = str(manifest_path.parent / source["path"])
        matches = sorted(glob.glob(pattern))
        if not matches:
            raise ValueError(f"No files match {pattern}")
        for name in matches:
            path = Path(name).resolve()
            if path in seen:
                raise ValueError(f"Duplicate input file: {path}")
            seen.add(path)
            selection = None
            if source["format"] in ("strace", "strace-host"):
                raw, selection = load_strace(path, host_only=source["format"] == "strace-host")
            else:
                raw = load_events(path, source["format"])
            converted = complete_events(raw)
            for event in converted:
                args = dict(event.get("args") or {})
                declared = args.get("clock_domain")
                if declared and declared != domain:
                    raise ValueError(f"Event clock contradicts manifest in {path}")
                args.update(source_file=str(path), source_clock_domain=domain, clock_domain=target)
                if source.get("role"):
                    args["source_role"] = source["role"]
                event["args"] = args
                if "ts" in event:
                    event["ts"] = number(event["ts"], "timestamp") * scale + offset
                if "dur" in event:
                    event["dur"] *= scale
            events.extend(converted)
            sources.append({"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                            "event_count": len(converted), "clock_domain": domain,
                            "calibration": calibration, "calibration_evidence": calibration_evidence,
                            "selection": selection, "role": source.get("role")})
    if not any(event.get("ph") == "X" for event in events):
        raise ValueError("No duration spans in capture")
    events.sort(key=lambda event: event.get("ts", 0))
    return {"traceEvents": events, "displayTimeUnit": "ms", "metadata": {
        "identity": spec["identity"], "target_clock_domain": target, "sources": sources,
        "capture_validation": spec.get("capture_validation", {}),
        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "formal_performance": False}}


def covered(intervals):
    total, end = 0.0, -math.inf
    for start, stop in sorted(intervals):
        if stop > end:
            total += stop - max(start, end)
            end = stop
    return total


def percentile(values, fraction):
    values = sorted(values)
    position = (len(values) - 1) * fraction
    lo = int(position)
    return values[lo] + (values[min(lo + 1, len(values) - 1)] - values[lo]) * (position - lo)


def analyze(trace, required_categories):
    events = complete_events(trace["traceEvents"])
    spans = [event for event in events if event.get("ph") == "X"]
    if not spans:
        raise ValueError("No duration spans")
    categories, names = defaultdict(list), defaultdict(list)
    correlation = {key: set() for key in ("request_id", "batch_id", "invocation_id", "rank")}
    for event in spans:
        categories[event.get("cat", "uncategorized")].append(event)
        names[event.get("name", "unnamed")].append(event["dur"])
    for event in events:
        args = event.get("args") or {}
        for key, values in correlation.items():
            value = args.get(key)
            if value is not None:
                values.add(str(value))
    issues = []
    target = trace.get("metadata", {}).get("target_clock_domain")
    if not target:
        issues.append("No explicit target clock domain; merge/normalize sources first")
    elif any(event.get("args", {}).get("clock_domain") != target for event in spans):
        issues.append("Duration spans have missing or conflicting clock domains")
    missing = sorted(set(required_categories) - set(categories))
    if missing:
        issues.append(f"Missing duration categories: {', '.join(missing)}")
    view = trace.get("metadata", {}).get("view_kind")
    if view == "serving-host-strace":
        expected = set(trace["metadata"]["expected_ranks"])
        observed = {e.get("args", {}).get("rank") for e in spans
                    if e.get("cat") == "strace.host" and e.get("args", {}).get("rank") is not None}
        if observed != expected:
            issues.append("Simpler host rank coverage differs from the selected deployment")
    validation = trace.get("metadata", {}).get("capture_validation", {})
    for field in ("dropped_events", "overflow_events"):
        if field not in validation:
            issues.append(f"Unverified capture integrity: {field}")
        elif type(validation[field]) is not int or validation[field] != 0:
            issues.append(f"Capture integrity failure: {field}={validation[field]}")
    for event in events:
        if event.get("name") == "capture.status" and event.get("args", {}).get("write_errors"):
            issues.append("Recorder reported write errors")
    recorder_fragments = defaultdict(list)
    for event in events:
        if "capture_sequence" in event.get("args", {}):
            recorder_fragments[(event["args"].get("source_file"), event.get("pid"))].append(event)
    for key, fragment in recorder_fragments.items():
        sequence = sorted(event["args"]["capture_sequence"] for event in fragment)
        if sequence != list(range(len(fragment))):
            issues.append(f"Missing/duplicate recorder events in {key}")
        if not any(event.get("name") == "capture.status" for event in fragment):
            issues.append(f"Recorder fragment not explicitly closed: {key}")
    for key in ("request_id", "batch_id", "invocation_id"):
        if not correlation[key]:
            issues.append(f"No correlation field: {key}")
    intervals = [(event["ts"], event["ts"] + event["dur"]) for event in spans]
    envelope = max(end for _, end in intervals) - min(start for start, _ in intervals)
    return {"analysis_ready": not issues, "issues": issues, "formal_performance": False,
            "analysis_scope": view or "requested_categories",
            "device_timing_available": "device" in categories,
            "device_pure_compute_us": None, "device_effective_us": None,
            "acceptance_evidence": False, "identity": trace.get("metadata", {}).get("identity"),
            "span_count": len(spans), "window_us": envelope,
            "covered_wall_us": covered(intervals),
            "correlation_unique_counts": {key: len(value) for key, value in correlation.items()},
            "categories": {category: {"count": len(rows),
                "sum_span_us": sum(event["dur"] for event in rows),
                "covered_wall_us": covered([(e["ts"], e["ts"] + e["dur"]) for e in rows])}
                for category, rows in sorted(categories.items())},
            "span_names": {name: {"count": len(durations), "sum_span_us": sum(durations),
                "p50_us": percentile(durations, 0.5), "p95_us": percentile(durations, 0.95)}
                for name, durations in sorted(names.items())},
            "limits": ["Coverage is not utilization or an inferred critical path.",
                       "Nested/thread/rank/category spans overlap; do not sum them as E2E latency.",
                       "Unique IDs do not prove complete cross-layer mapping; audit joins and counters."]}


def markdown(summary):
    lines = ["# Serving trace diagnostic summary", "",
             f"Analysis ready: {summary['analysis_ready']}; formal performance: false", "",
             "| Category | Spans | Sum span us (overlaps) | Covered wall us |",
             "|---|---:|---:|---:|"]
    for name, row in summary["categories"].items():
        lines.append(f"| {name} | {row['count']} | {row['sum_span_us']:.3f} | {row['covered_wall_us']:.3f} |")
    lines += ["", "## Issues", ""] + [f"- {issue}" for issue in summary["issues"]]
    lines += ["", "## Limits", ""] + [f"- {limit}" for limit in summary["limits"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    m = commands.add_parser("merge")
    m.add_argument("--manifest", required=True)
    m.add_argument("--output", required=True)
    a = commands.add_parser("analyze")
    a.add_argument("--trace", required=True)
    a.add_argument("--output", required=True)
    a.add_argument("--markdown")
    a.add_argument("--require-categories", nargs="+", default=["request", "scheduler", "runtime", "device"])
    args = parser.parse_args(argv)
    try:
        value = merge(args.manifest) if args.command == "merge" else analyze(
            json.loads(Path(args.trace).read_text()), args.require_categories)
        path = Path(args.output)
        if args.command == "merge":
            inputs = {Path(item["path"]) for item in value["metadata"]["sources"]}
            inputs.add(Path(args.manifest).resolve())
            inputs.update(Path(item["calibration_evidence"]["path"])
                          for item in value["metadata"]["sources"] if item["calibration_evidence"])
        else:
            inputs = {Path(args.trace).resolve()}
        outputs = [path] + ([Path(args.markdown)] if args.command == "analyze" and args.markdown else [])
        if len({p.resolve() for p in outputs}) != len(outputs) or any(p.resolve() in inputs for p in outputs):
            raise ValueError("Output paths must be distinct from each other and all inputs")
        for output in outputs:
            if output.exists():
                raise ValueError(f"Refusing to overwrite existing evidence: {output}")
        for output in outputs:
            output.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        if args.command == "analyze" and args.markdown:
            Path(args.markdown).write_text(markdown(value))
        return 2 if args.command == "analyze" and not value["analysis_ready"] else 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"trace error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
