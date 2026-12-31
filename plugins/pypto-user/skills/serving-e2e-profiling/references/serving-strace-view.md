# Serving and Simpler Host STRACE on One Timeline

## Prepare actual sources

1. Fix artifact, model, environment, requests and authorized ranks. Warm up per
   task, then capture a bounded serving/client window. Native host logs may cover
   the full run; select complete intersecting calls and count excluded warmup/build.
   The serving source must come from the service's explicit profile feature
   (the `pypto-serving` reference uses `SA_PROFILE_*` plus
   `/start_profile` and `/stop_profile`); `/metrics` and access logs are not a
   replacement for serving spans.
2. Save HTTP/scheduler/runner IDs, actual worker-ready records, PID start identity
   and scheduler allocation. Native `dev` may be logical, not a physical card ID.
3. Collect every rank's host STRACE and verify `ts/dur` units and clock. Same-host
   CLOCK_MONOTONIC shares an origin; other hosts, MONOTONIC_RAW and device counters
   require separate treatment. Do not zero sources independently.
4. Flush/close and retain results, counts and owned process/port/lock cleanup.
   Failed captures can support diagnosis while keeping their failure label.

## Host manifest

PIDs, ranks, devices and zero-loss counters below are examples, not measured values:

```json
{
  "schema": 1,
  "identity": {"artifact": "actual source/build digest", "workload": "actual frozen load"},
  "target_clock_domain": "host_monotonic",
  "capture_validation": {"dropped_events": 0, "overflow_events": 0},
  "rank_map": [{"pid": 12345, "rank": 0, "device_id": 8}],
  "rank_mapping_evidence": "worker-ready-and-allocation.json",
  "sources": [
    {"path": "server/*.jsonl", "format": "chrome", "role": "serving", "clock_domain": "host_monotonic"},
    {"path": "client/*.jsonl", "format": "chrome", "role": "serving", "clock_domain": "host_monotonic"},
    {"path": "native/*.log", "format": "strace-host", "role": "native", "clock_domain": "host_monotonic"}
  ]
}
```

Optional `profile_window_us: [start, end]` uses the same host clock. Without it,
the renderer takes the serving duration envelope. Serving recorder events remain
complete; only nonintersecting native spans are excluded. Intersecting spans
retain their full durations. Restore a previously rebased serving trace's known
origin first; without it do not claim a shared axis. Event clock annotations
must agree with their declared source.

`strace` is strict host input and rejects device records. `strace-host` explicitly
projects host records and records `excluded_device_records`. Unknown clocks,
malformed host records and decoded duplicate attributes still fail. Both retain
PID/TID/inv/HID, handle multiple markers per line and convert nanoseconds to
microseconds. Keep original device records for separate adaptation.

List actual worker PIDs/ranks/devices in `rank_map`. Duplicate mappings,
nonintersecting inputs or missing rank records fail. Every rank also needs a
real host model-run interval, not bind alone. Default names include `chip.run`,
`simpler_run`, `runner_run` and supported prefixed runner_run forms. For another
version use verified `native_model_run_names`.

Keep real native thread lanes: async operations in one rank may overlap, so
forcing them onto a fictitious serial thread is misleading. Unmapped controller
or facade spans remain under their own PID/TID. Mapping-file existence/hash
establishes traceability; inspect its content before accepting the mapping.
Native invocation keys use `PID:inv:HID`; serving IDs can differ and need an
actual dispatch mapping. Without that join, the tool provides a time view rather
than proved cross-layer causality.

## Render and check

Run the commands in [the skill entry](../SKILL.md), requiring
`request scheduler runtime strace.host` for this view. The output contains both
serving/client tracks and `NPU ... / rank ... - Simpler HOST` tracks with real
bind/run/validate or verified equivalents.

SA_PROFILE categories may differ. Normalize with an external semantic adapter
or require the actual categories; a name containing kernel does not establish
a device clock. Preserve category mapping and never add dummy events to pass.

The renderer retains absolute host microseconds. A shared, recorded origin can
be subtracted later, but not one origin per source. Disclose any prior clipping
of serving input and retain the complete raw-source audit.

## Optional device enhancement

- Default host run spans include execution/wait; device wall/pure compute/
  Effective timing is unavailable, not zero. Deliver this view without waiting
  for device calibration.
- Actual Device STRACE can supply whole-graph duration and device-domain gaps
  after matching PID/inv/HID/rank/epoch. Duration without a reliable start goes
  in a table rather than a fabricated span.
- Merge device tracks onto the host axis only with reliable clock mapping.
  Frequency and containment inside a host window do not provide an exact offset.
  Otherwise keep the host view and separate device view/statistics with uncertainty.
- Operator hotspots need separate proven single-pass task timing/PMU/dependencies.
  Whole-graph STRACE is not per-kernel attribution, and overlapping orchestration/
  scheduler spans cannot simply be added into device wall time.

Use the host view to find queueing, window handoffs, pre-bind futures/locks/
validation, submit, completion, sampling and retirement. Distinguish Python
preparer.bind from native chip.run.bind; names do not prove CPU compute.
Then inspect device-domain execution/gaps and collect only the missing internal
evidence. Clean matched benchmarks establish any performance gain.
