# Trace Data Contract

## Host view and optional device enhancement

The default deliverable merges serving/client and all actual ranks' native
Host STRACE on host monotonic time. See [the host procedure](serving-strace-view.md).
Its model spans are host observations. No device calibration is required.
Uncalibrated device counters stay in a separate view; their absence does not
remove the host deliverable.

## Manifest and formats

Paths/globs are relative to the manifest. Match one artifact, input and diagnostic
window; do not combine different benchmark runs. This is a format example:

```json
{
  "schema": 1,
  "identity": {
    "source_revision": "actual commit and dirty-tree digest",
    "model": "actual checkpoint identity",
    "runtime": "installed stack identities",
    "workload": "request/input digest, topology, chunk, prefix and MTP"
  },
  "target_clock_domain": "host_monotonic",
  "capture_validation": {"dropped_events": 0, "overflow_events": 0},
  "sources": [
    {"path": "raw/serving-profile/trace.json", "format": "chrome", "role": "serving", "clock_domain": "host_monotonic"},
    {"path": "raw/simpler-host-swimlane.json", "format": "chrome", "role": "native", "clock_domain": "host_monotonic"},
    {
      "path": "raw/device-normalized.json",
      "format": "chrome",
      "clock_domain": "npu-rank-0",
      "calibration": {
        "scale": 1.0,
        "offset_us": 12345.0,
        "evidence": "raw/actual-clock-calibration.json"
      }
    }
  ]
}
```

Replace identities and mappings with real evidence. Zero loss/overflow needs
collector support; deliberate exclusions are counted separately. Extend actual
rank coverage. Different hosts' monotonic clocks have distinct origins.

Chrome inputs are `{"traceEvents": [...]}`, event arrays or event-per-line JSONL.
The pinned Simpler `python -m simpler_setup.tools.strace_timing ... --swimlane`
command produces the native Chrome input and preserves real PID/TID lanes.
Use microseconds for `ts/dur`, not device cycles. Raw host STRACE uses nanoseconds
and the parser converts explicitly. Complete `X`, balanced synchronous `B/E`,
instant/counter/metadata and flow events are supported. Normalize unsupported
formats with a versioned adapter; do not silently skip them and claim completeness.

## Identity and clocks

Complete spans carry `name/cat/ph/ts/dur/pid/tid/args`. Suggested categories are
request, scheduler, runtime and device; preserve other profiler categories and
record any semantic mapping. Args carry applicable request, batch, invocation,
rank, phase, B, tokens, row/slot/position, chunk, prefix and accepted-count fields.
Map all requests of a batch instead of assigning its entire duration to one.

Actual device spans come from device timing. A wrapper's `device_wall_us` may
support a duration table but cannot supply a missing absolute start. Flow IDs
must be globally unique and tied to actual events, not nearest-time guesses.

Cross-domain mapping is `target_us = scale * source_us + offset_us`; duration
only scales. Do not shift an already matching clock again. Merge rejects absent
mapping evidence; retain separate device timing and the same-domain host view.
Invocation/rank/epoch agreement proves identity, not clock calibration. Frequency
converts cycles but does not give an offset.

If evidence only constrains device execution inside a host interval, preserve
the feasible offset range and uncertainty. Do not use its midpoint as exact
calibration or derive precise cross-domain gaps. The merger accepts evidenced
point mappings; interval constraints remain separate. Missing ranks/stages permit
only scoped partial conclusions.

## Tool interpretation

Merge retains source/manifest hashes, mapping configuration and counts. It rejects
duplicate files, invalid events, empty spans and unbalanced B/E, and does not
overwrite raw or existing evidence.

Generic analyze defaults to request/scheduler/runtime/device for an enhanced
view. The default host view explicitly requires
`request scheduler runtime strace.host`. It also checks request/batch/invocation
IDs and verified loss/overflow. Missing requirements produce a partial summary,
`analysis_ready=false` and exit 2. Readiness establishes basic analyzable structure,
not full causal joins, numerical correctness or final acceptance.

`sum_span_us` can double-count nesting/concurrency. `covered_wall_us` is interval
union coverage; different categories can overlap too. Diagnostic span percentiles
are not request TTFT/TPOT. Critical paths require actual dependencies/flows and
device graphs, not the longest span or simple subtraction.

`formal_performance` and `acceptance_evidence` remain false. Unmeasured pure
compute/Effective timing is null, not zero. Under
`analysis_scope=serving-host-strace`, readiness is host-scoped and
`device_timing_available=false`. A device category alone does not prove pure
compute. Keep source roles and projected-record counts with the view metadata.
