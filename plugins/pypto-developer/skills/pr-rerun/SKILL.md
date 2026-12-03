---
name: pr-rerun
description: Use when a contributor wants to preview or request CI reruns for their own open PR in an enrolled repository, or check a pr-rerun request's status.
---

# Rerun CI for a pull request

Use the contributor's own OS account and GitHub identity. Take the target
repository and PR number from the request or PR URL. Pass the full repository
name with `--repo` when a bare number could resolve to a different default.

## Preview and confirm

Use the installed `pr-rerun` client. On first use, run
`pr-rerun login --server "$service_https_url" --repo "$repo"` using the
deployment's HTTPS URL, or use `--netbird-server` for its configured NetBird
endpoint. Let the contributor complete GitHub device authorization. With an
existing login, `pr-rerun repos` lists the enrolled repositories visible to them.

```bash
pr-rerun "$pr_number" --repo "$repo"
```

Read back the preview of eligible workflows, jobs and rerun scope before
confirming. Ordinary CI retries failed jobs. A configured review workflow may
rerun all jobs. For a preview only, press Enter at `Confirm? [y/N]`. For a
rerun, obtain the contributor's confirmation of the preview before entering
`y`. A batch in one repository prompts separately for each PR. Use
`--verbose` to see why a run was excluded.

Record the request ID and Actions link. If confirmation was interrupted, look
up the original ID with `pr-rerun status "$request_id"` before considering a
retry. Report submission state from the service and test results from the new
Actions attempt.

When the user asks about recent failures, deployments that expose CI analytics
support `pr-rerun stats --repo "$repo" --days 7`. Where error excerpts are
enabled for the account, use `pr-rerun errors --repo "$repo" --days 7` and
inspect the selected record with `pr-rerun error "$error_id" --repo "$repo"`.

## PR comment alternative

On repositories that enable comment reruns, the PR author can post a new
top-level conversation comment containing exactly `/ci rerun`. Posting it
confirms the rerun for that PR. Use this path when the user asks to post the
command. Check Actions for the new attempt.

Never run the full system-test suite locally. Select cases
directly relevant to the changed or requested scope and use CI for the full
system-test suite.

[Contributor guide](https://github.com/pypto-tools/pto-toolbox/tree/main/pr-rerun-service#contributor-usage)
· [PR comment commands](https://github.com/pypto-tools/pto-toolbox/blob/main/pr-rerun-service/docs/comment-commands.md)
