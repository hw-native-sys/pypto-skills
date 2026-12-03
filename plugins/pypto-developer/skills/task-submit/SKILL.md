---
name: task-submit
description: Use when submitting a prepared Ascend NPU test with task-submit or pto-task, checking the shared device queue, or following an existing task's logs and status.
---

# Run a device test on a shared host

Use the installed `task-submit` (also exposed as `pto-task`) on the host where
the checkout and prepared artifacts live. Read `task-submit --help` for that
host's options and `task-submit --skill` for its device-use guidance if available.

## Submit the device step

Run the repository's build, dependency setup and input preparation before
requesting cards. Put device initialization, any hardware precheck and the
actual test in the same allocation. If the repository command already submits
its device step, invoke that command directly to avoid nesting queue jobs.

Use the repository's real test command in place of the example binary. Pick
the device count required by the test. Quote the payload so the job shell
expands `$TASK_DEVICE` to the physical IDs assigned by the queue.

```bash
task-submit --device auto --run './build/device_test --device "$TASK_DEVICE"'
```

For a two-card test that accepts a comma-separated device list, submit in the
background by omitting `--run`. Save the returned task ID.

```bash
task-submit --device auto --device-num 2 './build/two_card_test --device "$TASK_DEVICE"'
```

`--timeout` sets the queue wait limit in seconds. Set `--max-time` when the
expected device runtime needs a different execution limit. Preserve the
repository's device-pool and group-affinity settings.

## Follow an existing task

```bash
task-submit --list
task-submit --status "$task_id"
task-submit --log "$task_id"
task-submit --wait "$task_id"
```

After a disconnect, use the original ID on the submitting host. Report the
task's terminal state and exit code. For a requested stop, use `--cancel` on
your pending task or `--kill` on your running task after checking its ID and
state. For a requested retry, check the previous result first, then submit the
prepared device command again and track the new ID.

For a card-usage question, `task-submit --device-usage "$task_id"` shows the
samples recorded for that allocation. Check the valid sample coverage before
interpreting idle time. To see the submitting user's recent usage totals, run
`task-submit --stats --days 7`.

Never run the full system-test suite locally. Select cases
directly relevant to the changed or requested scope and use CI for the full
system-test suite.

[TaskQueue user guide](https://github.com/pypto-tools/npu-taskqueue)
