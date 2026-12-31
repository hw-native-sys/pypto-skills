---
name: agentx-board-record
description: Use when publishing an AgentX/AIPerf inference result to the PyPTO AgentX board at taskboard.pypto.cloud/agentx_board.html, including extracting metrics from an artifact directory and recording the framework, hardware model, card count, and model.
---

# Publish an AgentX result

Create exactly one board record for the run the user identified. This skill is
for completed AgentX/AIPerf runs; it does not run a benchmark or edit the
benchmark artifacts.

## Prepare and validate the record

Resolve the skill directory from the directory containing this file, then run
the bundled payload builder:

```bash
python3 "$SKILL_DIR/scripts/agentx_record.py" <artifact-dir> \
  --framework '<inference framework>' \
  --hardware '<hardware model>' \
  --cards <card-count> \
  --model '<model name>' > /tmp/agentx-import-profile.json
```

The four environment facts are required inputs. Do not infer them from a host
name, endpoint URL, tokenizer path, or a model alias in the result. Ask the user
when any is missing or ambiguous.

The builder prefers `profile_export_aiperf.json`, then falls back to the latest
valid JSON in that directory. It only locates and validates the JSON container;
it does not parse metrics or enforce submission policy. The emitted JSON is the
request body for `POST /api/agentx/import-profile`, with the original profile
under `profile` so the server remains the single authority for parsing.

## Enter the board record

Connect to the taskboard API at `https://taskboard.pypto.cloud` using the
user's personal API token. Load the token internally from
`PYPTO_TASK_API_TOKEN`, `PYPTO_TASK_API_TOKEN_FILE`, or
`~/.config/pypto-taskboard/token` (in that order); token files must have mode
`600` on Unix. Send `Authorization: Bearer <token>` on every API request,
including reads used for duplicate detection and save confirmation. If the
token is missing or rejected, ask the user to create or replace it under
**My account -> API tokens** and configure it locally. Never ask the user to
paste a token into chat, a shell command, a file created by this skill, or the
benchmark record, and never fall back to browser username/password login or
anonymous requests. Stop on 401/403 or redirects.

1. Call `GET /api/agentx/records` with the Bearer token and use its
   `models`, `frameworks`, and `hardwares` arrays for validation. Do not scrape
   `agentx_board.html` or duplicate the board's option lists locally.
2. Build one JSON request for `POST /api/agentx/import-profile` with the full
   normalized `profile` and explicit `model`, `framework`, `hardware`, and
   `chip_count` (`card_count`) values. Add `config_label`, `notes`, `result_dir`,
   `run_date`, `concurrency`, or `benchmark_id` when available. Use `dry_run:
   true` first when previewing or validating a record.
3. The server is the single parser and validator. It prefers
   `full_response_inter_token_latency`, performs `submission_valid` checks,
   validates the identity options, and deduplicates by `benchmark_id` and `id`.
   On HTTP 409 with `duplicate: true`, report the returned `existing` record and
   do not retry. Only set `allow_unsafe_override: true` when the sole invalid
   reason is `unsafe_override` and the user explicitly authorizes it.
4. After a successful import, call `GET /api/agentx/records` again and verify
   the saved row's benchmark ID, identity fields, and primary throughput. Do not
   add the optional P50 interaction or E2E P90 interaction chart metrics; they
   are intentionally outside this skill's current scope.

Do not submit if the form has no way to represent a required identity field or
if the saved row cannot be confirmed. Report the exact missing field or failed
confirmation instead of retrying blindly.

## Reporting

Return the board URL, the normalized benchmark ID, the identity values, the
primary metrics and units, and whether the record was newly created or already
existed. Mention any source fields that were unavailable rather than filling
them with zero.

## Scope and test boundary

Never run the full system-test suite locally. Run only checks directly relevant to the changed or requested scope, and use CI for the full system-test suite.
