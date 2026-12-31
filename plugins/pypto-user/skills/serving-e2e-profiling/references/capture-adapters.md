# Capture Adapters and Lifecycle

## Prefer the same-domain host view first

Some serving procedures collect verbose spans and Simpler Host STRACE with
device STRACE disabled. Device-named lanes in that view are host observations,
not native device counters. Do not inherit an example's model, rank count,
prefill count or decode-step convention.

Read the installed runtime's `strace_timing` parser and field definitions.
Records in one log can use different clocks. Deliver the host merge first;
extend device collection/calibration when an internal question needs it. See
[the host procedure](serving-strace-view.md).

## Existing service profilers

The selected serving runtime may provide HTTP, scheduler, engine or runner spans
and host STRACE output. Inspect its actual source, CLI help and documentation
before using profile switches or profile endpoints.
A standalone service does not automatically expose these interfaces.

Start a bounded window after task-defined warmup, command every worker to flush,
then merge per-process fragments. Record active level, interval and rank coverage.
API-only traces are not device profiles. Names such as `kernel.*` or `worker.run`
do not turn host wrappers into device compute. Duration-only `device_wall_us`
supports a table, not an invented start/end interval.

## Preflight a new or repaired entry on CPU

Exercise actual imports, launcher arguments, working directory and client flow,
replacing only necessary execution/network boundaries. This proves tooling,
not model correctness or device placement.

| Boundary | Check |
| --- | --- |
| Launcher/dependencies | Run the real CLI subprocess, including lazy recorder/parser/reference imports. Resolve resources from a declared root rather than accidental cwd; retain the complete dependency layout and hashes. |
| Environment/devices | Compare interpreters, libraries and visibility before/after activation. Scheduler physical allocation, visible list and in-process logical IDs differ; verify actual rank mapping again on device. |
| Web lifecycle | Use the actual API with CPU model substitutes to exercise health/metrics, ordinary/SSE requests, lifespan and SIGTERM. In-memory ASGI tests alone do not prove the real TCP launcher. |
| Client | Drive the real async load control with frozen fixtures. Verify request counts after preflight, fragmented SSE, IDs/tokens, errors/cancellation and recorder close. A successful seed is not a started workload. |

After dependency, copy or launch-path changes, repeat only affected subprocess
paths. During device capture check ready, warmup/seed, client start, actual
scheduling, raw records and close in order. A known startup error is a tooling
failure to report and clean up, not an indefinitely loading model.

## Independent service host adapter

The bundled recorder uses only the standard library. Load it from an external
diagnostic wrapper or implement equivalent opt-in instrumentation inside an
authorized source edit. A restricted final package must not depend on the skill
directory. Create recorders after process start; do not share open files/locks
across fork.

Preserve ASGI state, lifespan, exceptions and cancellation. A FastAPI handler
may access a module-global `app.state`; replacing that object with a plain
function can break requests even when startup succeeds. Prefer supported
middleware or a separate launcher wrapping the original app. If a proxy is
necessary, test its delegated properties and protocols with real handlers.
Observe the full response send without consuming/replaying/mutating the stream.

```python
# Use the task's external evidence directory in the actual diagnostic wrapper.
recorder = TraceRecorder(trace_dir, enabled=profiling_enabled)
with recorder.correlate(request_id=request_id):
    recorder.instant("request.queued", "request")
    with recorder.span("scheduler.prepare", "scheduler", batch_id=batch_id):
        prepare_real_batch()
# Instrument the original dispatch boundary; do not run the model a second time.
with recorder.correlate(batch_id=batch_id, invocation_id=invocation_id, rank=rank):
    with recorder.span("runtime.run_and_wait", "runtime"):
        run_real_program_once()
```

This illustrates placement, not a runnable model. Request spans must cover the
stream lifecycle rather than only returning a StreamingResponse. Distinguish
first-token write, SSE send and client receipt. Propagate IDs through async
queues, thread pools and subprocesses; ContextVar state does not cross process
boundaries automatically. Map batch request IDs, phases, rows, positions, slots,
chunks and prefix state; separate MTP propose/verify/restore and committed output.

Close in finally paths for normal stop, errors and cancellation, persist
`recorder.status()` and check `write_errors` plus the final capture.status event.
Do not rely only on atexit: servers can re-raise SIGTERM after lifespan teardown.
Recorder errors preserve the original business exception, but invalidate the
affected diagnostic. Select complete batch subtrees; count deliberate exclusions
separately from loss. Avoid huge per-token tensor dumps and confirm wins with
clean benchmarks after capture.

## Prefix seed and client accounting

Record shared prefix length, full seed length, templated prompt length and
generated tokens separately. A seed can contain an independent tail token;
validate its prefix, tail and complete prompt count against frozen IDs and API
semantics. Repair a wrong assertion with positive/negative controls rather than
deleting it or changing frozen requests.

Seed success is not a prefix hit. Save counter deltas before/after warmup and
diagnostic load with request identity and effective lengths. Keep seed, normal
warmup and measured requests distinct.

A bounded diagnostic can keep original output limits and cancel owned clients
once a declared observation condition is met. Count success, expected cancellation,
errors and real tokens; role-only/empty SSE and HTTP 200 are not generated tokens.
Expected cancellation is not full benchmark completion. Unreached conditions
or unexpected exits produce partial evidence.

## Native host logs and device collection

Use the host parser only for a verified version whose records include
`[STRACE] ... pid=... tid=... name=... ts=<ns> dur=<ns>` in host monotonic time.
It accepts multiple markers per line and strict mode rejects `clk=dev`.
Other versions need an explicit adapter instead of silently skipping bad records.

Parent stdout may omit native rank spans. Some runtimes switch to per-child
temporary logs and delete them on owner exit. Resolve the actual sink and
task/PID/rank/invocation/clock mapping. Prefer supported persistent output/flush;
otherwise preserve owned logs before cleanup. A version-bound read-only saver
may hold a confirmed file descriptor, recording PID start identity, file identity,
byte range/hash, growth, rotation and incomplete tails. One snapshot does not
prove closed capture; reconcile flush, final bytes and pending/loss counters.

For internal timing/PMU/dependencies use the pinned official mechanism and any
profiling playbook supplied by the active task workspace.
Inspect whether a helper executes a mutable graph twice. Use proven single-pass
capture or isolate/restore all state and outputs; KV length alone does not
restore convolution/recurrent state.

If public APIs cannot provide the required capture, investigate supported
alternatives first. Any private adapter is an explicit revision-bound external
diagnostic, not a universal SDK flag recipe. Check that original prepare/submit/
cleanup occur exactly once and business exceptions remain intact, first on CPU
then against real state/raw records. Otherwise choose an isolated probe; do not
patch a shared installation to bypass the restriction.

Archive per-dispatch DFX logs, dependencies and artifact identities before the
next call overwrites them. Reconcile expected tasks/ranks and dropped/overflow.
PMU aggregates, core busy and host waits are not complete device timelines.
Frequency converts units but does not align clocks. Never shift each log's first
event to zero. Same-host monotonic serving/native records can merge directly.

## Persist evidence and release resources

Use a new capture directory and retain raw fragments, manifest, mappings,
artifact/input hashes, counters and shutdown results. Use authorized persistent
diagnostics paths inside actual sandbox rules before temporary cleanup. Do not
change system permissions or shared installations to save evidence.

Capture, extra probes and recompilation must not compete with formal timing.
Follow the environment's device/job/timeout rules rather than hardcoding one
scheduler or device number. Deliver messages at a safe protocol boundary instead
of interrupting an expensive measurement merely to provide an update.
