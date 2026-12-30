# PyPTO Skills

This repository is the canonical source for portable skills shared across
PyPTO-related repositories. It publishes separate developer and user plugins
for Claude Code and Codex while keeping repository-specific workflows in their
own repositories.

## Plugins

### `pypto-developer`

Reusable repository development workflows:

- [`agentx-board-record`](plugins/pypto-developer/skills/agentx-board-record/SKILL.md) — publish a completed AgentX/AIPerf result to the board with the user's personal API token
- `clean-branches`
- `github-pr`
- `fix-pr`
- `git-commit`
- `create-issue`
- `fix-issue`
- `auto-pr`
- `create-task` — create and update project taskboard tasks with personal API tokens
- `read-task` — read a project task by hierarchy number without credentials
- `track-pr` — add a PR to a project’s pending merge list with a personal API token
- [`task-submit`](plugins/pypto-developer/skills/task-submit/SKILL.md) — submit a prepared Ascend device test, follow its logs, or reconnect to a queued task
- [`pr-rerun`](plugins/pypto-developer/skills/pr-rerun/SKILL.md) — preview and confirm CI reruns for your own open PRs and check a rerun request

These two skills use the clients available on the host. Run `task-submit` on
the shared Ascend machine and `pr-rerun` from a machine with access to your
team's rerun service.

Repository workflows discover and honor the consumer repository's policies,
test commands, issue forms, and commit conventions. Taskboard workflows use
`https://taskboard.pypto.cloud` for the `pypto`, `pypto-lib`, `serving`, and
`simpler` project spaces; `--project` selects the space and defaults to `pypto`.
The write skills require the user's own revocable API token. No credentials,
local task database, or SSH setup ship in the plugin.

### `pypto-user`

User-facing workflows shared by PyPTO and pypto-lib:

- `ais-bench-eval`
- `generate-ir-trace`
- `incore-profiling`
- `install-cann`
- `install-pypto-stack`
- `ring-heap-scope-stats`
- `serving-e2e-profiling`
- `setup-and-run`
- `vllm-ascend-e2e-profiling`
- `vllm-bench-perf`

`setup-and-run` owns the sequence and the gates that take a new user from a
fresh checkout to a validated model run; the consumer repository still owns its
own setup, platform, and model documentation.

Repository-specific setup, testing, review, kernel-style, and model workflows
remain in their owning repositories.

## Installation

Add this repository as a marketplace, then install either or both plugins.

Codex:

```bash
codex plugin marketplace add hw-native-sys/pypto-skills
codex plugin add pypto-developer@pypto-skills
codex plugin add pypto-user@pypto-skills
```

Claude Code:

```bash
claude plugin marketplace add hw-native-sys/pypto-skills
claude plugin install pypto-developer@pypto-skills
claude plugin install pypto-user@pypto-skills
```

## Layout

- `plugins/pypto-developer/` contains the developer plugin and its shared Git
  and GitHub references.
- `plugins/pypto-user/` contains the user plugin and its bundled profiling
  helpers.
- `.agents/plugins/marketplace.json` publishes the Codex marketplace.
- `.claude-plugin/marketplace.json` publishes the Claude Code marketplace.
- `skills` and `lib` are compatibility symlinks for existing submodule
  consumers of the developer bundle.
- `tests/` validates skill structure, plugin manifests, local links, and
  portability.

## Validation

Run the standard-library test suite with:

```bash
python -m unittest discover -s tests -v
```

Install the pinned CI tools and run the static checks with:

```bash
python -m pip install --requirement requirements-ci.txt
ruff check tests
ruff format --check tests
pyright
git ls-files -z -- '*.sh' | xargs -0 -r -n 1 bash -n
```

The push transaction runs repository-selected validation in the working
checkout at exactly the commit it is about to push. Executing that repository
code is governed by the harness permission controls that already gate the rest
of the workflow; there is no separate isolation boundary to configure.
