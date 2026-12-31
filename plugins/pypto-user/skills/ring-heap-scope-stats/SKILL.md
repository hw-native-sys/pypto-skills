---
name: ring-heap-scope-stats
description: Use when capturing and analyzing Simpler scope_stats DFX to measure per-ring heap peaks and calibrate serving ring_heap sizes for KV-cache capacity.
---

# Ring Heap Analysis with Simpler `scope_stats` DFX

Use this procedure to measure actual per-scope device heap usage across Simpler's
4-level ring arena (`[ring0, ring1, ring2, ring3]`), eliminate stale or
double-counted bounds in `_resource_policy()`, and reclaim wasted HBM into the
KV cache pool without risking ring wrap-around OOM.

Keep `scope_stats` collection strictly separate from clean performance runs.

---

## 1. Key Constraints & Version Boundaries

1. **Power-of-2 ring requirement:** `RunConfig._validate_ring_overrides()`
   requires every `ring_heap` entry to be a power of 2 (`>= 1024`; serving
   policy typically floors at `256 MiB`). Exceeding a power-of-2 boundary by
   even a few MiB (e.g., `4.10 GiB`) doubles the allocation (`4 → 8 GiB`).
2. **Dispatch-only DFX flag (`pypto >= #1872`):** `RunConfig.enable_scope_stats=True`
   is a runtime-only option — it does **not** change compiled IR or invalidate
   the JIT cache.
3. **Diagnostic DFX buffer overhead:** Enabling `scope_stats` reserves ~15–20
   MiB of device memory. If memory admission is already tight, temporarily lower
   `PYPTO_NATIVE_FUTURE_MARGIN_BYTES` (e.g., `268435456`) for the diagnostic
   capture instead of changing `pool_blocks` (which would change the compiled
   `key_pool` tensor shape and trigger recompilation).
4. **Per-dispatch retention requires `enable_chip_swimlane >= 1` (`pypto >= 28643d1ba` / `#3563`):**
   - `dfx_outputs/session-<worker UUID>/run-<dispatch ID>/rank*/d*/scope_stats/scope_stats.jsonl`
     and `handle.capture_directory` are **only created when `enable_chip_swimlane >= 1`**.
   - With **`PYPTO_SCOPE_STATS=1` alone (`enable_chip_swimlane=0`)**, `handle.capture_directory`
     is `None` and each submission still clears `dfx_outputs/rank*/d*` before the
     next dispatch (so earlier prefill `d*` outputs are overwritten by subsequent
     decode/drafter steps).
   - **Recommended multi-step capture:** enable both `PYPTO_SCOPE_STATS=1` and
     `PYPTO_CHIP_SWIMLANE=1` so every step is retained automatically. Note that
     chip swimlane executes two passes (dependency + timing), adding latency and
     mutating stateful paths twice — treat the capture strictly as diagnostic.
   - **Fallback (`enable_chip_swimlane=0` or older `pypto` such as `98752784`):**
     copy `dfx_outputs/rank*/d*` after each `worker.submit(...).result()` step
     (see any repo-local profiling playbook supplied by the active task workspace).
5. **Closed-session cleanup between runs:** Starting a new `DistributedWorker`
   profiling session deletes prior sessions marked with `.pypto-swimlane-closed`
   under the same output root. Move or archive previous `session-*` directories
   before starting a second capture round.

### Pre-Capture Capability Check (Read-Only)

Run a quick CPU-only check before allocating devices to verify what the
installed `pypto` build supports:

```bash
python -c "import inspect; from pypto.runtime import RunConfig, DistributedRunHandle; \
print('enable_scope_stats:', 'enable_scope_stats' in inspect.signature(RunConfig).parameters); \
print('capture_directory:', hasattr(DistributedRunHandle, 'capture_directory'))"
```

---

## 2. Wire the Opt-In `PYPTO_SCOPE_STATS` Toggle

In the serving runtime's `RunConfig` construction (e.g., `serving/runtime.py`),
parse the opt-in environment variable defensively (avoiding `int("")` or
`"true"` crashes) while keeping the default `False`:

```python
scope_stats = os.environ.get("PYPTO_SCOPE_STATS", "").strip().lower() in ("1", "true", "yes", "on")
self.runconfig = RunConfig(
    platform="a2a3",
    distributed_config=DistributedConfig(device_ids=list(config.devices), num_sub_workers=0),
    ring_heap=tuple(self.resource_policy["ring_heap_bytes"]),
    enable_chip_swimlane=chip_swimlane,
    enable_scope_stats=scope_stats,
)
```

---

## 3. Capture the True Worst-Case Peak

1. Archive or move any previous `session-*` directories under
   `<build_output>/run-*/dfx_outputs/` so a new worker session does not prune
   them.
2. Launch the server with `PYPTO_SCOPE_STATS=1` **and** `PYPTO_CHIP_SWIMLANE=1`
   (for automatic per-dispatch `session-*/run-*` retention on `pypto >= 28643d1ba`),
   at the target `--max-num-batched-tokens` and `--long-prefill-token-threshold`.
   If you must keep `PYPTO_CHIP_SWIMLANE=0` or run on an older `pypto`, copy
   `dfx_outputs/rank*/d*` after every dispatch instead.
3. Send concurrent prompts so that `num_prompts × prompt_tokens` reaches
   `max_num_batched_tokens`, and include multi-token decode so prefill, decode,
   and drafter dispatches (`drafter_mtp3_fwd`, `seed_drafter_mixed_cache`) are
   all captured in one run — auxiliary dispatches can dominate a different ring
   such as `ring2`.
4. Fetch `/metrics` to record the exact `allocated_rows` / `actual_rows` of the
   peak invocation so you can normalize per-row usage accurately.

---

## 4. Parse `scope_stats.jsonl`

`scope_stats.jsonl` files are written under
`<build_output>/run-*/dfx_outputs/session-*/run-*/rank*/d*/scope_stats/scope_stats.jsonl`
(when `enable_chip_swimlane >= 1` on `pypto >= 28643d1ba`) or under
`dfx_outputs/rank*/d*/scope_stats/scope_stats.jsonl` (single-step / manual
snapshots). The header record contains `heap_max`, `task_window_max`,
`dep_pool_max`, `tensormap_max`, `fatal`, and `dropped`; subsequent lines are
scope `begin`/`end` events with `ring`, `depth`, `site`, `heap_start`,
`heap_end`, etc.

Run the following script to scan **all** ranks (`rank*`) and **all** captured
dispatches for the true global high-water mark per ring (optionally filter to a
single `SESSION_FILTER=session-<UUID>` and cap only verbose per-file printing
via `MAX_PRINT`):

```python
import glob, json, os

root = os.path.join(
    os.environ.get("PYPTO_SERVING_CACHE_DIR", "."),
    "build/build_output",
)
session_filter = os.environ.get("SESSION_FILTER", "").strip()
max_print = int(os.environ.get("MAX_PRINT", "20"))

pattern = (
    os.path.join(root, "**", session_filter, "**/rank*/d*/scope_stats/scope_stats.jsonl")
    if session_filter
    else os.path.join(root, "**/rank*/d*/scope_stats/scope_stats.jsonl")
)
files = sorted(glob.glob(pattern, recursive=True), key=os.path.getmtime, reverse=True)
print(f"Matched {len(files)} scope_stats.jsonl files (printing top {min(len(files), max_print)} details)")

global_peaks = {}
warnings = []
for idx, path in enumerate(files):
    if os.path.getsize(path) == 0:
        continue
    peaks, tw_peaks, dp_peaks, sites = {}, {}, {}, {}
    header = None
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            if header is None and "heap_max" in r:
                header = r
                continue
            if header is None:
                continue
            ring = r.get("ring")
            if ring is None:
                continue
            cap = header["heap_max"][ring]
            hs, he = r.get("heap_start", 0), r.get("heap_end", 0)
            used = he - hs if he >= hs else (cap - hs + he)
            if used > peaks.get(ring, -1):
                peaks[ring] = used
                sites[ring] = (r.get("site"), r.get("depth"), r.get("phase"))
            tw = r.get("task_window_end", 0) - r.get("task_window_start", 0)
            if tw < 0:
                tw += header["task_window_max"][ring]
            tw_peaks[ring] = max(tw_peaks.get(ring, 0), tw)
            dp = r.get("dep_pool_end", 0) - r.get("dep_pool_start", 0)
            if dp < 0:
                dp += header["dep_pool_max"][ring]
            dp_peaks[ring] = max(dp_peaks.get(ring, 0), dp)

    if header is None:
        continue
    rel = os.path.relpath(path, root)
    if header.get("fatal") or header.get("dropped", 0) > 0:
        warnings.append(f"WARNING: {rel} reported fatal={header.get('fatal')} dropped={header.get('dropped', 0)}")
    if idx < max_print:
        print(f"\n=== {rel} (records={header.get('total', 0)}) ===")
    for ring in sorted(peaks):
        cap = header["heap_max"][ring]
        pct = (peaks[ring] / cap * 100.0) if cap > 0 else 0.0
        site, depth, phase = sites[ring]
        if idx < max_print:
            print(
                f"  ring{ring}: peak={peaks[ring]:>12,} B ({peaks[ring]/(1024**3):.3f} GiB)"
                f" / {cap/(1024**3):.2f} GiB ({pct:.1f}%)"
                f" | tw={tw_peaks[ring]} | dp={dp_peaks[ring]} | {site} d={depth} ({phase})"
            )
        if peaks[ring] > global_peaks.get(ring, (-1,))[0]:
            global_peaks[ring] = (peaks[ring], cap, site, rel)

for w in warnings:
    print(f"\n{w}")

print("\n=== GLOBAL RING PEAKS (ALL RANKS & DISPATCHES) ===")
for ring in sorted(global_peaks):
    used, cap, site, rel = global_peaks[ring]
    pct = (used / cap * 100.0) if cap > 0 else 0.0
    print(f"  ring{ring}: {used/(1024**3):.3f} / {cap/(1024**3):.2f} GiB ({pct:.1f}%) | {site} | {rel}")
```

---

## 5. Calibrate `_resource_policy()` & Reclaim KV Cache

1. **Scale row-proportional rings:** For each ring whose usage scales with
   `rows` (typically `ring1` and `ring2`), compute
   `bytes_per_row = peak_bytes / allocated_rows` and scale to
   `max_num_batched_tokens`.
2. **Keep fixed-window rings unscaled:** Inner rings that hold fixed chunk
   windows (e.g., `ring3` holding a fixed 4096-token GDN varlen prefill window)
   do not shrink with smaller `rows` and do not grow past the window size.
3. **Audit stale or double-counted terms in `_resource_policy()`:**
   - Workspaces moved into nested `with pl.scope():` blocks belong to inner
     rings (`ring2`/`ring3`), not `ring1`.
   - Separate program dispatches (e.g., `seed_drafter_mixed_cache` vs
     `decode_target_and_draft`) are not live concurrently on `ring1` — take
     `max(...)`, not `+`.
4. **Preserve headroom:** Leave at least 20–30% margin below each power-of-2
   ring cap for dynamically scaled rings (`ring1`, `ring2`). Fixed-window inner
   rings whose tensor sizes are statically invariant across `rows` and `batch`
   may safely operate closer to their cap once verified at the full window.
5. **Adjust `pool_blocks` (when not auto-derived from `ring_heap`):** For
   services whose `pool_blocks` is derived from a fixed baseline rather than
   computed directly from remaining HBM after `ring_heap`, apply the signed
   delta `(baseline_ring_bytes - sum(ring_heap_bytes)) // kv_block_bytes`
   before `compile_programs()` so shrinking `ring_heap` reclaims KV blocks and
   increasing any ring cap correspondingly deducts KV blocks.
6. **Clean verification:** Turn `PYPTO_SCOPE_STATS=0` (and
   `PYPTO_CHIP_SWIMLANE=0`), restore default `PYPTO_NATIVE_FUTURE_MARGIN_BYTES`,
   and verify memory admission + EN/ZH correctness at the full
   `max_num_batched_tokens`.

---

## 6. Reference Case: Qwen3.8-27B TP2 (Ascend A3, `max_num_batched_tokens=16384`)

Measured on `2026-12-07` with `pypto 98752784` (CANN 9.0.0) on an
`allocated_rows = 14,144` prefill step (`bucket=16`) +
`seed_drafter_mixed_cache` dispatch:

| Ring | Old Cap | Measured (`14,144` rows) | Scaled (`16,384` rows) | Calibrated Cap | Saved |
|---|---:|---:|---:|---:|---:|
| `ring0` | 0.25 GiB | `0 B` (`12.9 MiB` decode) | ~0.013 GiB | **0.25 GiB** | 0 |
| `ring1` (`target`) | 8.00 GiB | `2.581 GiB` (`191.3 KiB/row`) | `2.989 GiB` | **4.00 GiB** | **-4.00 GiB** |
| `ring2` (`target` / `seed_drafter`) | 2.00 GiB | `0.031` / `0.540 GiB` | `0.625 GiB` | **1.00 GiB** | **-1.00 GiB** |
| `ring3` (GDN 4096-tok window) | 0.50 GiB | `0.479 GiB` (fixed) | `0.479 GiB` | **0.50 GiB** | 0 |
| **Total** | **10.75 GiB** | — | — | **5.75 GiB** | **-5.00 GiB** |

Note: `ring3` (`0.479 / 0.50 GiB`, 4.2% margin) is exempt from the 20–30%
scaling headroom rule because its GDN varlen workspace is fixed at a 4096-token
chunk window regardless of `rows` or `batch` (verified invariant at full batch).

Removing the obsolete `gdn_c16_declared_workspace` (+304 MiB, moved to `ring3`)
and non-concurrent `draft_gather_workspace` (+168 MiB, separate dispatch)
lowered `root_bound` from `4.103 GiB → 3.707 GiB` and `layer` from
`1.887 GiB → 0.840 GiB`, reclaiming **5.00 GiB/rank** (+1,204 KV blocks →
`5,008` total blocks / 641k tokens at `--max-num-batched-tokens 16384`).

## Scope and test boundary

Never run the full system-test suite locally. Run only checks directly relevant to the changed or requested scope, and use CI for the full system-test suite.
