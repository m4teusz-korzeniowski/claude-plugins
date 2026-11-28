---
name: mr
description: Push the current task branch, open (or update) its merge request on GitLab or pull request on GitHub into the base branch, and drive the pipeline or checks to green, fixing failures. Use when committed work on a task branch is ready for review, when the user asks for a merge request or pull request (MR, PR), or to check and fix failing CI of the current branch. Also available as /git:mr [extra instructions].
argument-hint: "[extra instructions]"
---

Get the committed work on the current task branch into a merge request (a pull request on GitHub)
with passing CI. Work on your own. Merge only when the user asked for it. Talk to the user in
their language.

Extra instructions from the user (may be empty): $ARGUMENTS

## Tools

Find the host from `git remote get-url origin`.

- **GitLab**: GitLab MCP tools when the session has them (names such as `save_merge_request`,
  `create_merge_request`, `list_merge_requests`, `get_pipeline`, `list_pipelines`, `get_job`),
  otherwise `glab` (`glab mr create`, `glab mr view`, `glab ci status`, `glab ci trace`).
- **GitHub**: GitHub MCP tools when the session has them, otherwise `gh` (`gh pr create`,
  `gh pr view`, `gh pr checks`, `gh run view --log-failed`).

If none is available, push the branch and give the user the link that `git push` prints.

## 1. Preconditions

- The current branch is a task branch: not long-lived (`main`, `master`, `develop`, `release/*`) and
  not agent-generated (a tool prefix such as `claude/` or `wip/` with a random name, or a random
  suffix). Otherwise create or rename the task branch as git:commit step 1 describes.
- The work is committed: if `git status --porcelain` shows changes that belong to the task, run
  git:commit first.
- The base branch: `develop` when `origin/develop` exists, otherwise the default branch.
- The branch is up to date with the base: `git fetch origin` and check
  `git rev-list --count HEAD..origin/<base>`. If the base moved on, rebase onto `origin/<base>`, run
  the relevant tests again (git:commit step 4) and continue; resolve simple conflicts yourself, stop
  and report complex ones.

## 2. Push

`git push -u origin <branch>` for a new branch. After a rebase of an already pushed branch, use
`git push --force-with-lease`. Never push to a long-lived branch and never use `--force`.

## 3. Open or update the merge request

Look for an open merge request with this source branch first; update it instead of opening a second
one.

- **Target**: the base branch.
- **Title**: follow the repository's recent merge request titles; without history, use the subject
  convention of the commits (for a single commit, its subject).
- **Description**: a short summary of what changed and why, a list of the main changes, how it was
  tested, and anything the reviewer should look at. Use the repository's template when there is one
  (`.gitlab/merge_request_templates/`, `.github/pull_request_template.md`).
- No AI attribution anywhere: no "Generated with Claude Code", no Co-Authored-By lines, no links to
  AI tools.
- On GitLab, enable "delete source branch" when the tool allows it. Don't open a draft unless the
  user asked.

## 4. CI

Find the latest pipeline (GitLab) or check runs (GitHub) for the branch.

- **Running or pending**: if the session has a way to wait for background work (a monitor, a
  background command, a scheduled wake-up), wait and check again; otherwise report the link and the
  state and stop.
- **Failed**: read the log of each failed job. If the failure comes from the change, fix it, commit
  the fix with git:commit and push. Repeat up to three times. If a job fails for reasons outside the
  change (runner problems, flaky infrastructure, missing CI variables), don't change code: report it.
- **Passed**: done, unless the user asked to merge: then merge it and report the merge commit.

## 5. Summary

Report in two or three lines: the merge request link, its target, the CI state, and what the user
still has to do (review, merge).
