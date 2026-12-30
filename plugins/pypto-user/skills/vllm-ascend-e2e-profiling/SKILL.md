---
name: vllm-ascend-e2e-profiling
description: Use when capturing a vLLM-Ascend online serving window with the release-supported torch-npu profiler and correlating per-rank traces with the request workload.
---

# vLLM-Ascend online profiling

Use this skill for an actual vLLM-Ascend service request window when operator execution, host/device synchronization, and per-rank model execution must be measured together. The profiler is diagnostic and adds overhead. Run a clean benchmark separately for TTFT, TPOT, and throughput.

The reference implementation is the checked-out `vllm-ascend/` source tree. Its worker calls `torch_npu.profiler.profile` from `vllm_ascend/profiler/torch_npu_profiler.py`. The online `/start_profile` and `/stop_profile` endpoints are available only when `--profiler-config` contains `"profiler": "torch"`.

Do not use `ms_service_profiler` or `SERVICE_PROF_CONFIG_PATH` for this skill.

## Prepare the environment

Load the CANN and runtime environment selected by the task and workspace before importing torch, torch_npu, or vLLM. Use the workspace's device launcher and authorized allocation. Record the task ID where available, `ASCEND_RT_VISIBLE_DEVICES`, the visible-to-logical rank map, vLLM and vLLM-Ascend revisions or wheel versions, torch, torch-npu, CANN, model path, and exact launch command.

## Launch configuration

Pass the profiler configuration to `--profiler-config` as one JSON string. If the configuration is stored in a file, pass its contents. Use a unique output directory for each run. Keep stack and memory collection off unless the question requires them because they add overhead.

Reuse the serving configuration from the task's benchmark contract. Preserve topology, context length, scheduler budgets, prefix-cache policy, speculation settings and execution mode. Inspect `vllm serve --help` and the checked-out launch scripts for the installed release. When matching a graph-mode baseline, retain its graph settings and verify graph initialization and replay in the server log.

With a direct launcher, set `MODEL_PATH` from the task and populate the Bash array `SERVING_ARGS` with the benchmark server's non-profiling arguments. Replace the example `torch_profiler_dir` with the run's absolute output directory.

```bash
PROFILER_CONFIG='{
  "profiler": "torch",
  "torch_profiler_dir": "/absolute/evidence/vllm-profile",
  "torch_profiler_with_stack": false,
  "torch_profiler_with_memory": false
}'

vllm serve "$MODEL_PATH" "${SERVING_ARGS[@]}" \
  --profiler-config "$PROFILER_CONFIG"
```

## Capture sequence

1. Create a fresh evidence directory and save `environment.txt`, the launch command, the client command, and the task ID.
2. Start the server on the assigned devices. Wait for `/health` and verify the model endpoint. A server started without the profiler config returns 404 from `/start_profile`.
3. Complete any declared warmup before starting the measured window.
4. Send `POST /start_profile` directly to the serving port and save its JSON response.
5. Send the requested profiling workload. When comparing traces, match the actual prompt payloads, request count, arrival policy, concurrency, output limits, and sampling and stop settings. Record any deliberate window reduction and the coverage it retains. Save request IDs, status codes, generated token counts, and client timestamps.
6. Wait until every request finishes, then wait briefly for profiler flush.
7. Send `POST /stop_profile` directly to the serving port and save its JSON response. Keep the server log until every per-rank profiler file is closed.

The API control example is:

```bash
curl --noproxy '*' -fsS -X POST http://127.0.0.1:${PORT}/start_profile \
  -H 'Content-Type: application/json' > "$EVIDENCE/profile-start.json"

curl --noproxy '*' -fsS -X POST http://127.0.0.1:${PORT}/stop_profile \
  -H 'Content-Type: application/json' > "$EVIDENCE/profile-stop.json"
```

Do not use health checks as measured requests. Do not include startup or model loading in the selected serving window.

## Analyze torch-npu output

The configured directory contains one `*ascend_pt` output directory per worker or profiler session. Preserve the raw directories. Analyze each completed directory with the installed torch-npu package.

```bash
python - <<'PY'
from torch_npu.profiler.profiler import analyse
analyse('/absolute/evidence/vllm-profile/<worker>_ascend_pt')
PY
```

Record the resulting `ASCEND_PROFILER_OUTPUT` path. Inspect at least `trace_view.json`, `kernel_details.csv`, `operator_details.csv`, `op_statistic.csv`, `api_statistic.csv`, and `step_trace_time.csv` when they exist. Use the trace for temporal relationships and CSV files for aggregate kernel/operator comparisons. Keep rank suffixes and worker identity when combining outputs.

If a release provides `msprof --export` or another documented converter for the generated `ascend_pt` directory, use it only after `analyse` and save the converter command and version. Do not run `msprof` against an incomplete directory or overwrite raw data.

## Validate the capture

Check all of the following before calling the profile complete.

- Every expected TP/DP worker has a raw profiler directory or an explicit startup failure record.
- `/start_profile` and `/stop_profile` both returned success.
- The trace contains the measured request window and model execution steps.
- Request count, input length, output length, concurrency, speculative decoding, prefix cache, graph mode, and scheduler limits match the workload contract.
- Generated output counts and HTTP statuses match the client records.
- The `ASCEND_PROFILER_OUTPUT` directories contain operator and step data.
- No profiler exception, dropped-data warning, device reset, or shutdown flush failure was silently ignored.

Missing rank data is reported as missing. It is not treated as zero time. Do not merge rank timelines by concatenating JSON. Preserve rank metadata and join records using request, batch, or invocation IDs. If only timestamps are available, label the correlation as approximate.

## Report

Return the evidence directory, raw per-rank `ascend_pt` directories, analyzed `ASCEND_PROFILER_OUTPUT` directories, profiler configuration, environment and version records, launch and client commands, request results, and a concise comparison of host scheduling, communication, model execution, and kernels. State the exact profiler mode and whether stack or memory collection was enabled. A torch-npu profile is diagnostic evidence and does not establish a clean benchmark result or a speedup.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `/start_profile` returns 404 | Relaunch with `--profiler-config` and `"profiler":"torch"`. |
| Profiler directory is empty | Verify the directory is absolute and writable by every worker. Check worker logs before retrying. |
| Only one rank has data | Check task allocation and the visible-to-logical rank map. Preserve the partial capture. |
| `analyse` fails | Wait for `/stop_profile` and worker shutdown, then analyze a copy of the raw `ascend_pt` directory. |
| Torch profiler startup fails | Preserve the failure, inspect the installed vLLM-Ascend profiler wrapper and torch-npu pairing, then use a fresh evidence directory after correction. |
| Trace is too large | Reduce measured requests or profiler options. Keep the raw capture and document the reduced window. |

## Source references

- `vllm-ascend/docs/source/developer_guide/performance_and_debug/service_profiling_guide.md`
- `vllm-ascend/vllm_ascend/profiler/torch_npu_profiler.py`
- `vllm-ascend/vllm_ascend/worker/worker.py`

## Scope and test boundary

Never run the full system-test suite locally. Run only checks directly relevant to the changed or requested scope, and use CI for the full system-test suite.
