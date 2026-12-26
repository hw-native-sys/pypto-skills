#!/usr/bin/env python3
"""Build an AgentX import-profile request from an AIPerf artifact directory."""

import argparse
import json
import sys
from pathlib import Path


class RecordError(Exception):
    pass


def load_profile(directory):
    preferred = directory / "profile_export_aiperf.json"
    candidates = [preferred] if preferred.is_file() else sorted(
        directory.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    for path in candidates:
        try:
            with path.open(encoding="utf-8") as handle:
                profile = json.load(handle)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(profile, dict):
            return path, profile
    raise RecordError(f"未找到有效 AIPerf JSON: {directory}")


def build_payload(args):
    directory = Path(args.artifact_dir).expanduser().resolve()
    if not directory.is_dir():
        raise RecordError(f"产物目录不存在: {directory}")
    source, profile = load_profile(directory)
    payload = {
        "profile": profile,
        "model": args.model,
        "framework": args.framework,
        "hardware": args.hardware,
        "chip_count": args.cards,
        "result_dir": str(directory),
    }
    for name in ("notes", "config_label", "run_date", "benchmark_id"):
        value = getattr(args, name)
        if value:
            payload[name] = value
    if args.concurrency is not None:
        payload["concurrency"] = args.concurrency
    print(f"读取 profile: {source}", file=sys.stderr)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact_dir")
    parser.add_argument("--framework", required=True)
    parser.add_argument("--hardware", required=True)
    parser.add_argument("--cards", required=True, type=int)
    parser.add_argument("--model", required=True)
    parser.add_argument("--config-label")
    parser.add_argument("--notes")
    parser.add_argument("--run-date")
    parser.add_argument("--concurrency", type=int)
    parser.add_argument("--benchmark-id")
    args = parser.parse_args()
    if args.cards < 1 or (args.concurrency is not None and args.concurrency < 1):
        parser.error("--cards 和 --concurrency 必须为正整数")
    try:
        print(json.dumps(build_payload(args), ensure_ascii=False, indent=2))
    except RecordError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
