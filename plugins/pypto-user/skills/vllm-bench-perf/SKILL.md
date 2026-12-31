---
name: vllm-bench-perf
description: Use when measuring endpoint TTFT, TPOT, and throughput with the vLLM benchmark client or an offline engine under a task workload contract.
---

# vLLM performance benchmarking (`vllm bench`)

The `vllm bench` CLI measures serving latency and throughput. It provides the subcommands `serve` (an online client that targets an endpoint), `throughput` (offline, using its own engine), and `latency` (offline). This document describes a complete from-scratch workflow and uses the synthetic `random` dataset, so no dataset download is required.

Use the task's pinned client, model, tokenizer, endpoint, input/output lengths,
concurrency, request count, sampling, prefix-cache and MTP settings. The numbers
below are examples. Keep diagnostic profiling separate from clean performance
runs; for bottleneck attribution use [serving-e2e-profiling](../serving-e2e-profiling/SKILL.md).

---

## 1. Prerequisites

- Use the Python version supported by the task-selected vLLM revision.
- For the **`serve`** subcommand (online client): only the vllm package and a reachable OpenAI-compatible endpoint are required; no accelerator is needed on the client.
- For the **`throughput`** and **`latency`** subcommands (offline): vLLM starts its own engine and requires model weights and a supported accelerator/backend. Ascend execution requires a compatible vLLM-Ascend stack. These commands measure that engine, not the PyPTO model executor; use `serve` to measure a running PyPTO endpoint.

## 2. Installation (from scratch)

First reuse a compatible installed client and check `vllm bench serve --help`.
If installation is necessary, use an isolated client environment and the task's
selected vLLM version; preserve the paired PyPTO/Ascend runtime environment.
`vllm bench` is included with the vllm package:

```shell
conda create -n vllm python=3.11 -y
conda activate vllm
python -m pip install "vllm==$VLLM_VERSION"  # set VLLM_VERSION to the selected version
vllm bench serve --help        # confirm that the CLI is available
```

The selected wheel can bring substantial torch/backend dependencies. A source
checkout may provide `benchmarks/benchmark_serving.py` as a lighter client;
in vLLM source checkouts it requires only `httpx` and `aiohttp`. Verify that
revision's requirements and help before using it. Record client revision,
invocation and actual versions with the results.

## 3. Prepare a server endpoint

The `serve` subcommand is a client and requires a running OpenAI-compatible
endpoint. For PyPTO, use the task's actual service launcher. For a vLLM baseline,
use its selected backend and topology; this is a minimal launch example:

```shell
MODEL=<model-id-or-path>
PORT=8000
vllm serve "$MODEL" --port "$PORT" --served-model-name "$MODEL"
```

Wait for readiness and verify a real request through the selected API. Use the
task's warmup and measurement protocol; retain cache/MTP state and success counts.

## 4. `vllm bench serve` — online serving performance (recommended, `random` dataset)

The `random` dataset generates synthetic prompts in process, with fully controllable input and output lengths and no download:

Check the installed client's help for supported flags and defaults before
adapting this example, especially ramp-up, sampling and plotting options.

```bash
# random-input-len / random-output-len : per-request token lengths (prefill-bound versus decode-bound regime)
# num-prompts          : number of requests
# request-rate inf     : maximum-throughput stress test (default); use a finite value for Poisson arrivals
vllm bench serve \
  --backend vllm \
  --model "$MODEL" \
  --base-url http://localhost:$PORT \
  --endpoint /v1/completions \
  --dataset-name random \
  --random-input-len 1024 \
  --random-output-len 128 \
  --num-prompts 200 \
  --request-rate inf
```

**Load-pattern flags** (these control how traffic is generated):
- `--request-rate` — the target request rate in requests per second. The default value, `inf`, issues all requests immediately, producing a maximum-throughput stress test; a finite value produces Poisson arrivals.
- `--burstiness` — the Gamma distribution shape parameter. A value of 1.0 produces Poisson traffic; values below 1.0 produce bursty traffic; values above 1.0 produce uniform traffic. This flag takes effect only when `--request-rate` is finite.
- `--max-concurrency` — a cap on the number of concurrent in-flight requests, used to simulate gateway backpressure.
- Ramp-up: `--ramp-up-strategy linear|exponential --ramp-up-start-rps … --ramp-up-end-rps …`.
- Sampling: `--temperature`, `--top-p`, and `--top-k`.

`--ignore-eos` requests that EOS not shorten the configured output limit; use it
only when required by the workload and supported by the endpoint. Verify actual
generated lengths rather than assuming every request reaches that limit. Set
`--tokenizer <path>` when the served model ID does not resolve to the selected
tokenizer. For chat, confirm actual prompt token counts after template application.

**Saving and visualizing results.** Use `--save-result --save-detailed --result-dir ./out` to persist the results, and use `--plot-timeline --plot-dataset-stats` to generate HTML charts.

To feed the serving-blueprint performance contract, normalize each saved JSON
with the bundled offline converter. It accepts one result or a JSON list, and
can merge explicitly declared rounds/points without inventing missing values:

```bash
python "$SKILL_DIR/scripts/normalize_bench_result.py" \
  --input ./out/result.json --output ./evidence/baseline.json \
  --engine vllm-ascend --engine-version "$VLLM_VERSION" \
  --workload-sha256 "$WORKLOAD_SHA256" --identity-spec-sha256 "$SPEC_SHA256"
```

The converter is fail-closed: engine/version identity, workload/spec digests,
failed requests, missing required metrics, NaN or infinite values, and
inconsistent point metadata are errors. Keep the raw JSON next to the normalized
artifact.

For a clean Ascend baseline, use the portable collector with an explicit launch
or attach mode. It waits for `/health`, sends a real completion probe, performs
declared warmups, records each `vllm bench` exit code, and never adds a profiler
configuration:

```bash
bash "$SKILL_DIR/scripts/collect_vllm_ascend_baseline.sh" \
  --model "$MODEL" --port "$PORT" --output-dir "$EVIDENCE_DIR" \
  --launch-cmd "$LAUNCH_CMD" --input-len 1024 --output-len 128 \
  --num-prompts 200 --max-concurrency 16 --rounds 3
```

Use `--attach-url` instead of `--launch-cmd` when the service is managed by the
caller. The collector does not select devices, model paths, or scheduler queues.

**Reported metrics.** Successful requests; benchmark duration; request throughput (req/s); output token throughput (tok/s); total token throughput; **TTFT** (mean, median, and p99); **TPOT** (mean, median, and p99); and **ITL** (mean, median, and p99).

## 5. `vllm bench throughput` — offline throughput

This subcommand starts its own vLLM engine and therefore requires vLLM, a supported accelerator, and the model weights:

```bash
vllm bench throughput \
  --model "$MODEL" \
  --dataset-name random \
  --random-input-len 1024 --random-output-len 128 \
  --num-prompts 1000
```

Result line: `Throughput: X requests/s, Y total tokens/s, Z output tokens/s`.

## 6. `vllm bench latency` — offline latency

This subcommand measures single-request or batch latency and starts its own engine. For the full set of options, run `vllm bench latency --model "$MODEL" --help`.

## 7. Interpreting the results

- **TTFT** (time to first token) — the latency before the first token is produced; it is the dominant component of perceived responsiveness.
- **TPOT** (time per output token, excluding the first token) — the per-token decode time.
- **ITL** (inter-token latency) — the per-token latency, including variance.
- **Throughput** — `req/s` reflects end-to-end capacity, and output `tok/s` reflects generation bandwidth.

Load-pattern recommendations by objective:

| Objective | `--request-rate` | `--max-concurrency` | `--burstiness` |
|---|---|---|---|
| Maximum throughput (most common) | `inf` | a finite cap | not applicable |
| Realistic Poisson traffic | finite (5–20) | unset | 1.0 |
| Bursty or stress testing | high finite | unset | 0.1–0.5 |
| Latency profiling | low finite | unset | 2.0–5.0 |

For exploratory capacity work, sweep input/output lengths, request rate and
concurrency to locate saturation. Formal comparisons retain the frozen workload;
do not lower its load to improve latency. Report the task's required percentiles
and throughput definitions, plus successful/failed requests and actual token
counts. Additional p99 statistics are descriptive, not a new acceptance gate.

## 8. Selection and caveats

- To measure a **running endpoint**, use `serve`, which acts as a client against any OpenAI-compatible endpoint.
- To measure **offline engine** throughput or latency, use `throughput` or `latency`; each starts its own engine and requires a supported accelerator.
- `--request-rate inf --max-concurrency <N>` is the standard maximum-throughput configuration.
- Backends and endpoints: use `--backend vllm` with `/v1/completions` for raw completions, and `--backend openai-chat` with `/v1/chat/completions` for chat and multimodal requests.
- The `random` dataset is sufficient for performance testing. The remaining datasets (`sharegpt`, `sonnet`, `hf`, and `custom`) model realistic traffic shapes and are optional.

## Scope and test boundary

Never run the full system-test suite locally. Run only checks directly relevant to the changed or requested scope, and use CI for the full system-test suite.
