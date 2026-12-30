"""将 serving 和各 rank 的 Simpler HOST 区间渲染到同一 host-monotonic 轴。

不执行 NPU 操作，不猜测 device clock，也不把 Host wait 转换成 kernel 时间。
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

try:
    from .trace_tools import merge, number
except ImportError:
    from trace_tools import merge, number


def render(manifest_path):
    manifest_path = Path(manifest_path).resolve()
    spec = json.loads(manifest_path.read_text())
    if spec.get("target_clock_domain") != "host_monotonic":
        raise ValueError("Combined HOST view requires host_monotonic")
    roles = {s.get("role") for s in spec["sources"]}
    if roles != {"serving", "native"}:
        raise ValueError("Sources must declare serving and native roles")
    for source in spec["sources"]:
        if source["clock_domain"] != "host_monotonic" or source.get("calibration"):
            raise ValueError("Use normalized same-host monotonic sources; device clocks need a separate view")
        if source["role"] == "native" and source["format"] not in ("chrome", "strace", "strace-host"):
            raise ValueError("Native sources must be Chrome swimlane output or raw host STRACE records")
        if source["role"] == "serving" and source["format"] != "chrome":
            raise ValueError("Normalize serving sources to Chrome events first")
    mapping = spec.get("rank_map", [])
    if not mapping:
        raise ValueError("rank_map is required; do not infer physical IDs from rank numbers")
    by_pid, ranks, devices = {}, set(), set()
    for row in mapping:
        if any(type(row.get(k)) is not int or row[k] < 0 for k in ("pid", "rank", "device_id")):
            raise ValueError("rank_map needs nonnegative integer pid/rank/device_id")
        if row["pid"] in by_pid or row["rank"] in ranks or row["device_id"] in devices:
            raise ValueError("Duplicate rank/PID/device mapping; split captures across process restarts")
        by_pid[row["pid"]] = row
        ranks.add(row["rank"])
        devices.add(row["device_id"])
    evidence = spec.get("rank_mapping_evidence")
    if not evidence:
        raise ValueError("rank_mapping_evidence is required")
    evidence = (manifest_path.parent / evidence).resolve()
    if not evidence.is_file():
        raise ValueError("Missing rank mapping evidence")
    joined = merge(manifest_path)
    events = joined["traceEvents"]
    serving = [e for e in events if e.get("args", {}).get("source_role") == "serving"]
    serving_spans = [e for e in serving if e.get("ph") == "X"]
    if not serving_spans:
        raise ValueError("No serving duration spans")
    if any(e.get("cat") == "device" or e.get("args", {}).get("clk") == "dev"
           for e in events if e.get("args", {}).get("source_role") == "native"):
        raise ValueError("Do not put device-clock events in the native HOST source")
    if any(e.get("cat") == "device" or e.get("args", {}).get("clk") == "dev" for e in serving_spans):
        raise ValueError("Do not put device-counter events in the serving HOST source")
    low = min(e["ts"] for e in serving_spans)
    high = max(e["ts"] + e["dur"] for e in serving_spans)
    window = spec.get("profile_window_us", [low, high])
    if len(window) != 2:
        raise ValueError("profile_window_us must contain two timestamps")
    start, end = (number(x, "profile window") for x in window)
    if start >= end or max(low, start) >= min(high, end):
        raise ValueError("Invalid/non-overlapping serving profile window")
    selected, excluded = [], Counter()
    observed, model_ranks, native_keys, mapped_records = set(), set(), set(), 0
    run_names = spec.get("native_model_run_names", ["simpler_run", "chip.run", "runner_run",
                                                  "simpler_run.runner_run", "chip.run.runner_run"])
    if not isinstance(run_names, list) or not run_names or any(not isinstance(x, str) or not x for x in run_names):
        raise ValueError("native_model_run_names must be nonempty STRACE stage names")
    for original in events:
        e = dict(original)
        args = dict(e.get("args", {}))
        if args.get("source_role") == "native" and e.get("ph") != "M" and not (
            e["ts"] + e.get("dur", 0) >= start and e["ts"] <= end
        ):
            excluded[args.get("source_role", "unknown")] += 1
            continue
        if args.get("source_role") == "native":
            # Controller/facade threads carry worker dispatch and retirement
            # spans but are not part of the rank map. Keep them in the native
            # host category; rank annotations remain limited to mapped workers.
            e["cat"] = "strace.host"
            row = by_pid.get(e["pid"])
            args.update(native_pid=e["pid"], native_tid=e["tid"],
                        timing_scope="host_runtime_including_device_wait")
            if row is not None:
                # Keep real OS threads separate: async spans can overlap within a rank.
                e["cat"] = "strace.host"
                args.update(rank=row["rank"], physical_device=row["device_id"])
                observed.add(row["rank"])
                if e.get("name") in run_names:
                    model_ranks.add(row["rank"])
                mapped_records += 1
                if args.get("native_invocation_id"):
                    native_keys.add(args["native_invocation_id"])
                elif args.get("inv") is not None:
                    # Native --swimlane output carries the runtime identity as
                    # (pid, inv, hid), while the harness contract calls it
                    # invocation_id. Preserve that exact identity for joins.
                    native_id = f"{e['pid']}:{args['inv']}:{args.get('hid', '')}"
                    args["invocation_id"] = native_id
                    native_keys.add(native_id)
        e["args"] = args
        selected.append(e)
    if observed != ranks:
        raise ValueError(f"Missing native host spans overlapping profile for ranks {sorted(ranks - observed)}")
    if model_ranks != ranks:
        raise ValueError(f"Missing model execution HOST spans for ranks {sorted(ranks - model_ranks)}")
    lane_pairs = {(e["pid"], e["tid"]) for e in selected if e.get("cat") == "strace.host"}
    # Override metadata for mapped worker PIDs only; no synthetic timing spans.
    selected = [e for e in selected if not (
        e.get("ph") == "M" and e.get("pid") in by_pid
        and e.get("name") in ("process_name", "thread_name")
    )]
    for pid, row in sorted(by_pid.items(), key=lambda item: item[1]["rank"]):
        selected.append({"ph": "M", "name": "process_name", "pid": pid,
                         "args": {"name": f"NPU {row['device_id']} / rank {row['rank']} — Simpler HOST"}})
    for pid, tid in sorted(lane_pairs):
        selected.append({"ph": "M", "name": "thread_name", "pid": pid, "tid": tid,
                         "args": {"name": f"HOST runtime thread {tid}"}})
    selected.sort(key=lambda e: (0 if e.get("ph") == "M" else 1, e.get("ts", 0)))
    joined["traceEvents"] = selected
    joined["metadata"].update(
        view_kind="serving-host-strace", expected_ranks=sorted(ranks), rank_map=mapping,
        rank_mapping_evidence={"path": str(evidence), "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()},
        profile_window_us=[start, end], excluded_nonoverlapping_events=dict(excluded),
        native_rank_host_spans=mapped_records, native_invocation_keys=len(native_keys),
        native_model_run_names=run_names, model_host_ranks=sorted(model_ranks),
        invocation_identity_join_verified=False,
        # This viewer does not infer a parent-to-child invocation mapping from timestamps.
        device_timing_available=False, device_pure_compute_us=None, device_effective_us=None,
        limitations=[
            "Rank lanes are HOST observations, including device execution wait; not pure kernels.",
            "Device STRACE exclusions are counted per source; raw files are unchanged.",
            "Rank map evidence must be checked against actual ready logs and allocation by the caller.",
            "Request/batch to native PID/inv/HID joins require independent capture evidence.",
            "All serving recorder events are retained; only non-overlapping native spans are filtered.",
            "Whole native spans are retained, not clipped; analyze the declared window explicitly.",
            "A combined view does not imply calibrated device clocks, global zero loss or performance acceptance.",
        ],
    )
    return joined


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        value = render(args.manifest)
        forbidden = {args.manifest.resolve(), Path(value["metadata"]["rank_mapping_evidence"]["path"])}
        forbidden.update(Path(s["path"]) for s in value["metadata"]["sources"])
        if args.output.resolve() in forbidden or args.output.exists():
            raise ValueError("Refusing to overwrite input or existing evidence")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as stream:
            json.dump(value, stream, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            stream.write("\n")
        print(json.dumps({"output": str(args.output), "view_kind": "serving-host-strace",
                          "host_ranks": value["metadata"]["expected_ranks"],
                          "native_host_spans": value["metadata"]["native_rank_host_spans"],
                          "device_timing_available": False}))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"trace error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
