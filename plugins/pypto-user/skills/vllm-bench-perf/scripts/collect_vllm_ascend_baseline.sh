#!/usr/bin/env bash
# Collect a clean, profiling-disabled vLLM serving baseline.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: collect_vllm_ascend_baseline.sh --model MODEL --output-dir DIR
  (--attach-url URL | --launch-cmd COMMAND) [workload options]

Required:
  --model MODEL                 Served model identifier.
  --output-dir DIR              Evidence directory to create.
  --attach-url URL              Use an already running service, or
  --launch-cmd COMMAND          Start an owned service with this command.

Workload options:
  --port PORT                   Port used with --launch-cmd.
  --input-len TOKENS            Random input length (default: 128).
  --output-len TOKENS           Random output length (default: 32).
  --num-prompts COUNT           Requests per round (default: 10).
  --request-rate RPS            vLLM request rate (default: inf).
  --max-concurrency COUNT       Required concurrency point for the evidence.
  --num-warmups COUNT           Successful warmup probes (default: 0).
  --case-id ID                  Performance case identifier (default: clean).
  --rounds COUNT                Number of clean rounds (default: 1).
  --backend NAME                vLLM backend (default: vllm).
  --endpoint PATH               vLLM endpoint (default: /v1/completions).
  --ready-timeout SECONDS       Readiness timeout (default: 120).
  --help                        Show this message.
EOF
}

model=""
port=""
output_dir=""
attach_url=""
launch_cmd=""
input_len="128"
output_len="32"
num_prompts="10"
request_rate="inf"
max_concurrency=""
num_warmups="0"
case_id="clean"
rounds="1"
backend="vllm"
endpoint="/v1/completions"
ready_timeout="120"

while (($#)); do
  case "$1" in
    --model) model=${2:?missing value for --model}; shift 2 ;;
    --port) port=${2:?missing value for --port}; shift 2 ;;
    --output-dir) output_dir=${2:?missing value for --output-dir}; shift 2 ;;
    --attach-url) attach_url=${2:?missing value for --attach-url}; shift 2 ;;
    --launch-cmd) launch_cmd=${2:?missing value for --launch-cmd}; shift 2 ;;
    --input-len) input_len=${2:?missing value for --input-len}; shift 2 ;;
    --output-len) output_len=${2:?missing value for --output-len}; shift 2 ;;
    --num-prompts) num_prompts=${2:?missing value for --num-prompts}; shift 2 ;;
    --request-rate) request_rate=${2:?missing value for --request-rate}; shift 2 ;;
    --max-concurrency) max_concurrency=${2:?missing value for --max-concurrency}; shift 2 ;;
    --num-warmups) num_warmups=${2:?missing value for --num-warmups}; shift 2 ;;
    --case-id) case_id=${2:?missing value for --case-id}; shift 2 ;;
    --rounds) rounds=${2:?missing value for --rounds}; shift 2 ;;
    --backend) backend=${2:?missing value for --backend}; shift 2 ;;
    --endpoint) endpoint=${2:?missing value for --endpoint}; shift 2 ;;
    --ready-timeout) ready_timeout=${2:?missing value for --ready-timeout}; shift 2 ;;
    --help|-h) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

[[ -n "$model" && -n "$output_dir" ]] || { echo "--model and --output-dir are required" >&2; usage >&2; exit 2; }
[[ -n "$attach_url" || -n "$launch_cmd" ]] || { echo "choose --attach-url or --launch-cmd" >&2; exit 2; }
[[ -z "$attach_url" || -z "$launch_cmd" ]] || { echo "--attach-url and --launch-cmd are mutually exclusive" >&2; exit 2; }
[[ -z "$launch_cmd" || -n "$port" ]] || { echo "--port is required with --launch-cmd" >&2; usage >&2; exit 2; }
[[ "$max_concurrency" =~ ^[1-9][0-9]*$ ]] || { echo "--max-concurrency must be a positive integer" >&2; usage >&2; exit 2; }
[[ "$launch_cmd" != *"--profiler-config"* ]] || { echo "clean baseline launch must not contain --profiler-config" >&2; exit 2; }
case "$endpoint" in
  /v1/completions|/v1/chat/completions) ;;
  *) echo "--endpoint must be /v1/completions or /v1/chat/completions" >&2; exit 2 ;;
esac
[[ "$rounds" =~ ^[1-9][0-9]*$ && "$num_warmups" =~ ^[0-9]+$ && "$ready_timeout" =~ ^[1-9][0-9]*$ ]] || {
  echo "rounds, num-warmups, and ready-timeout must be positive integers (warmups may be zero)" >&2; exit 2;
}

mkdir -p "$output_dir"
output_dir=$(cd "$output_dir" && pwd)
if [[ -n "$(find "$output_dir" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
  echo "output directory is not empty: $output_dir" >&2
  exit 2
fi
printf 'started_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$output_dir/environment.txt"
{
  printf 'uname='; uname -a
  printf 'python='; python -V 2>&1 || true
  printf 'vllm='; vllm --version 2>&1 || true
  printf 'vllm_pip='; python -m pip show vllm 2>&1 || true
  printf 'npu_smi=\n'; npu-smi info 2>&1 || true
  printf 'model=%q\n' "$model"
  printf 'base_url=%q\n' "${attach_url:-http://127.0.0.1:$port}"
} >> "$output_dir/environment.txt"

base_url=${attach_url%/}
service_pid=""
if [[ -n "$launch_cmd" ]]; then
  base_url="http://127.0.0.1:$port"
  printf 'launch_cmd=%s\n' "$launch_cmd" > "$output_dir/launch-command.txt"
  setsid bash -c "$launch_cmd" > "$output_dir/service.log" 2>&1 &
  service_pid=$!
fi

cleanup() {
  if [[ -n "$service_pid" ]] && kill -0 "$service_pid" 2>/dev/null; then
    kill -- -"$service_pid" 2>/dev/null || true
    wait "$service_pid" 2>/dev/null || true
  fi
}
trap cleanup EXIT

ready=0
for ((attempt = 1; attempt <= ready_timeout; attempt++)); do
  if curl -fsS --noproxy '*' --connect-timeout 2 --max-time 5 \
    "$base_url/health" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if ((ready == 0)); then
  echo "service did not become healthy: $base_url/health" >&2
  printf 'health_exit_code=1\n' > "$output_dir/collection-exit-code.txt"
  exit 1
fi

if [[ "$endpoint" == "/v1/completions" ]]; then
  probe_payload=$(python3 -c 'import json, sys; print(json.dumps({"model": sys.argv[1], "prompt": "ping", "max_tokens": 1}))' "$model")
else
  probe_payload=$(python3 -c 'import json, sys; print(json.dumps({"model": sys.argv[1], "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}))' "$model")
fi
probe_url="$base_url$endpoint"
set +e
curl -fsS --noproxy '*' --connect-timeout 5 --max-time 30 "$probe_url" \
  -H 'Content-Type: application/json' -d "$probe_payload" \
  > "$output_dir/probe-response.json"
probe_status=$?
set -e
printf '%s\n' "$probe_status" > "$output_dir/probe-exit-code.txt"
if ((probe_status != 0)); then
  printf 'probe_exit_code=%s\n' "$probe_status" > "$output_dir/collection-exit-code.txt"
  exit 1
fi

for ((warmup = 1; warmup <= num_warmups; warmup++)); do
  set +e
  curl -fsS --noproxy '*' --connect-timeout 5 --max-time 30 "$probe_url" \
    -H 'Content-Type: application/json' -d "$probe_payload" \
    > "$output_dir/warmup-${warmup}.json"
  warmup_status=$?
  set -e
  printf '%s\n' "$warmup_status" > "$output_dir/warmup-${warmup}.exit-code.txt"
  if ((warmup_status != 0)); then
    printf 'warmup_%d_exit_code=%s\n' "$warmup" "$warmup_status" > "$output_dir/collection-exit-code.txt"
    exit 1
  fi
done

overall_status=0
printf 'model=%q\nbase_url=%q\nendpoint=%q\nbackend=%q\n' "$model" "$base_url" "$endpoint" "$backend" > "$output_dir/commands.txt"
for ((round = 1; round <= rounds; round++)); do
  round_dir="$output_dir/round-${round}"
  mkdir -p "$round_dir"
  command=(vllm bench serve --save-result --save-detailed --metric-percentiles 50,95
    --percentile-metrics ttft,tpot --result-dir "$round_dir" --backend "$backend"
    --model "$model" --base-url "$base_url" --endpoint "$endpoint"
    --dataset-name random --random-input-len "$input_len" --random-output-len "$output_len"
    --num-prompts "$num_prompts" --request-rate "$request_rate")
  if [[ -n "$max_concurrency" ]]; then
    command+=(--max-concurrency "$max_concurrency")
  fi
  command+=(--metadata "case_id=$case_id" "concurrency=$max_concurrency"
    "prompt_tokens=$input_len" "output_tokens=$output_len"
    "warmup_requests=$num_warmups")
  printf 'round_%d=' "$round" >> "$output_dir/commands.txt"
  printf '%q ' "${command[@]}" >> "$output_dir/commands.txt"
  printf '\n' >> "$output_dir/commands.txt"
  set +e
  "${command[@]}" > "$round_dir/stdout.log" 2>&1
  status=$?
  set -e
  printf '%s\n' "$status" > "$round_dir/exit-code.txt"
  ((status == 0)) || overall_status=1
done

printf 'completed_utc=%s\noverall_exit_code=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$overall_status" \
  > "$output_dir/collection-exit-code.txt"
exit "$overall_status"
