---
name: ais-bench-eval
description: Use when evaluating model or OpenAI-compatible endpoint accuracy with AISBench datasets, including installation, configuration, subset checks, and failed-score diagnosis.
---

# AISBench Accuracy Evaluation

AISBench sends dataset requests to an inference endpoint and scores predictions.
Use the task's dataset, split, template, sampling, output budget and acceptance
threshold. The client does not start or validate the model service for you.
Confirm interfaces against the selected AISBench revision rather than assuming
every release matches.

## Prepare the client and endpoint

Use a Python version supported by the selected AISBench revision. Use the
task's existing environment when specified. A separate client environment may
be created only when compatible with that environment contract.

When a source checkout is required, use the official AISBench repository and
pin the task-selected revision before installing. The checkout root below is a
working directory chosen for this client, not a model or service dependency.

```bash
git clone https://github.com/AISBench/benchmark.git aisbench
cd aisbench
git checkout <selected-aisbench-revision>
python -m pip install -e . --use-pep517
python -m pip install -r requirements/api.txt
python -m pip install -r requirements/extra.txt
ais_bench -h
```

For a package-only setup, install the task-selected AISBench package and its
documented API extras instead. API dependencies support an OpenAI-compatible
served-model configuration; offline model or vision dependencies are needed only
for those backends. Resolve config and dataset roots through the selected
installation's documented mechanism.

Start the task's real OpenAI-compatible service first. Match served model ID,
host/port and required API. Check model discovery where provided and a real
`/v1/chat/completions` request; a models response or HTTP 200 alone is insufficient.
For example, after defining MODEL and PORT:

```bash
curl -sf "http://localhost:$PORT/v1/models"
curl -sf "http://localhost:$PORT/v1/chat/completions" \
  -H 'Content-Type: application/json' \
  -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"ping\"}],\"max_tokens\":1}"
```

## Download and inspect datasets

From the pinned checkout, use its dataset download helper for supported text
datasets; synthetic data may be bundled:

```bash
bash download_datasets.sh
```

The helper manages the checkout's dataset directory and may create aliases for
archive naming differences. For one dataset, use its verified block rather than
downloading every corpus.

The helper covers 19 text benchmarks: MMLU, CMMLU, C-Eval, GSM8K, MATH, AIME
2024, AIME 2025, BBH, GPQA, HellaSwag, WinoGrande, PIQA, ARC, HumanEval, MBPP,
AGIEval, TriviaQA, DROP and MMLU-Pro. The built-in `synthetic` dataset needs no
download. Where archive names differ, the helper creates lowercase directory
symlinks; aliases may include `BBH` to `bbh`, `ARC` to `arc`, `drop_simple_eval`
to `drop`, `physicaliqa-train-dev` to `piqa`, `ceval-exam` to `ceval`, and
`aime` to `aime2024`. Inspect the selected checkout before relying on any alias.

Check the actual required split and sample count. Historical examples include
57 MMLU subjects, 67 CMMLU subjects and 1319 GSM8K test records; these are checks
for those source datasets, not universal counts or a replacement for version identity.

## Configure the run

| Purpose | AISBench source location |
| --- | --- |
| API model config | `ais_bench/benchmark/configs/models/vllm_api/vllm_api_general_chat.py` |
| Dataset configs | `ais_bench/benchmark/configs/datasets/<dataset>/*.py` |
| Dataset data | `ais_bench/datasets/<dataset>/` |

Verify model-config field meanings in the selected version:

- `model`: served identifier matching the endpoint, with tokenizer/model path
  resolved as required by the client.
- `host_ip` / `host_port`: actual endpoint address.
- `batch_size`: API request concurrency, not model execution batch.
- `generation_kwargs`: sampling and supported chat-template settings, including
  task-selected thinking mode.
- `max_out_len`: per-request output limit large enough for the task's reasoning
  workload and within service context capacity.
- `retry`: bounded transient request retries.

Dataset definitions specify prompt, retriever, inferencer, evaluator, answer
processing, paths and splits. Freeze those choices and verify their meanings in
the selected revision.

Examples from the source catalog include `ceval_gen_5_shot_str.py`,
`mmlu_gen_5_shot_chat_prompt.py`, `cmmlu_gen_5_shot_cot_chat_prompt.py` and
GSM8K `gsm8k_gen_4_shot_cot_chat_prompt.py`,
`gsm8k_gen_0_shot_cot_chat_prompt.py`, `gsm8k_gen_0_shot_noncot_chat_prompt.py`.
A filename containing cot does not by itself define the actual requested output;
inspect the template and postprocessor.

The source CLI resolves `--models` and `--datasets` by config filename under the
checkout's config tree, not an arbitrary absolute file. Place custom configs in
the matching config namespace and avoid ambiguous names; otherwise a file-match
error can result.

## Run and monitor

```bash
ais_bench --models vllm_api_general_chat.py \
  --datasets <dataset_config>.py \
  -w outputs/<run_name>
```

Use the environment's supported background/session mechanism for long runs and
retain its PID/log identity. Common source options are `-m all|infer|eval|viz`,
`-r [timestamp]` for compatible reuse, `--debug` for foreground single-process
diagnosis and `--summarizer <name>.py`. Check current help before using them.
Do not infer success merely because a background command was accepted.

Typical output layout:

```text
outputs/<run_name>/<timestamp>/
  predictions/<model>/<dataset>.jsonl
  results/<model>/<dataset>.json
  summary/summary_<timestamp>.{md,csv,txt}
  logs/infer/<model>/<dataset>.out
```

Monitor prediction counts, progress, connection/service errors and inference
logs. Read the actual final summary and denominator. Plain dataset rows and
subject-weighted rows can represent different aggregations; select the metric
required by the task. Partial predictions, endpoint health and missing summaries
cannot establish full accuracy acceptance.

## Task-defined subset prechecks

The task controls when a fixed subset runs and how it relates to performance and
full-split evaluation. Do not turn a historical subset size or ordering into a
universal gate.

Read dataset, output budget, concurrency and threshold from inputs. Freeze
dataset revision, split, sample IDs and scoring before candidate evaluation.
Build a separate subset run through supported configuration, checking actual
requests, predictions, scored count and denominator across subjects. Do not
guess a CLI limit flag or truncate full-run predictions to fabricate a precheck.

Retain independent outputs, per-question results, valid summary, errors and
truncation. Predictions from different source/runtime identities do not qualify
the candidate. Passing a subset establishes only that subset result; full-split
evaluation and reuse permissions remain task-defined. Deferred quality is not a pass.

## Diagnose failed runs and scores

| Symptom | Investigation |
| --- | --- |
| All subjects fail with connection errors / RUNNER-TASK-001 | Confirm server process, port, client host_port and actual API response. A startup reuse-status warning alone may be harmless; inspect its context. |
| Warmup stalls, then no predictions | Check service/NPU state and logs, not just the client progress line. An empty summary is not a measured zero. |
| All samples finish but score is 0.00 | Inspect raw gold/prediction pairs and output tails; distinguish answer extraction/template mismatch from damaged model output. |
| Summary contains only dashes | There is no valid score. Check prediction count, failures and scoring configuration; with predictions present inspect extraction and output quality. |

For a prediction file selected explicitly:

```bash
python - "$PREDICTIONS_FILE" <<'PY'
import json
import sys
with open(sys.argv[1]) as stream:
    for index, line in enumerate(stream):
        if index == 3:
            break
        item = json.loads(line)
        print('GOLD:', repr(str(item.get('gold'))[:50]))
        print('PRED tail:', repr(item.get('prediction', '')[-120:]))
PY
```

A correct answer missed by the postprocessor needs a justified, consistent
scoring/configuration repair, preserving old results. Garbled tokens require
model/service diagnosis. Report dataset/split, completed/scored counts, score,
request errors, output truncation, identities and outstanding acceptance limits.

## Scope and test boundary

Never run the full system-test suite locally. Run only checks directly relevant to the changed or requested scope, and use CI for the full system-test suite.
