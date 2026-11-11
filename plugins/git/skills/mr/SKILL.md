---
name: mr
description: Push the current task branch, open (or update) its GitLab merge request into the base branch and drive the pipeline to green, fixing failures. Use when committed work on a task branch is ready for review, when the user asks for a merge request (MR, PR), or to check and fix a failing pipeline of the current branch. Also available as /git:mr [extra instructions].
argument-hint: "[extra instructions]"
---

Get the committed work on the current task branch into a merge request with a passing pipeline.
Work on your own. Merging is the user's call: never merge, never enable auto-merge. Talk to the
user in their language.

Extra instructions from the user (may be empty): $ARGUMENTS

## Tools

Prefer the GitLab MCP tools when the session has them (tool names such as `save_merge_request`,
`create_merge_request`, `list_merge_requests`, `get_merge_request`, `get_pipeline`, `list_pipelines`,
`get_job`); otherwise use `glab` (`glab mr create`, `glab mr view`, `glab ci status`, `glab ci trace`).
If neither is available, push the branch and give the user the merge request link that `git push`
prints.

## 1. Preconditions

- The current branch is a task branch: not protected (`main`, `master`, `develop`, `release/*`) and
  not agent-generated (`claude/...`, random suffix). Otherwise run git:new-task first.
- The work is committed: if `git status --porcelain` shows changes that belong to the task, run
  git:commit first.
- The base branch: `develop` when `origin/develop` exists, otherwise the default branch.
- The branch is up to date with the base: `git fetch origin` and check
  `git rev-list --count HEAD..origin/<base>`. If the base moved on, rebase onto `origin/<base>`, run
  the relevant tests again (git:commit step 4) and continue; resolve simple conflicts yourself, stop
  and report complex ones.

## 2. Push

`git push -u origin <branch>` for a new branch. After a rebase of an already pushed branch, use
`git push --force-with-lease`. Never push to a protected branch and never use `--force`.

## 3. Open or update the merge request

Look for an open merge request with this source branch first; update it instead of opening a second
one.

- **Target**: the base branch.
- **Title**: follow the repository's recent merge request titles; without history, use the subject
  convention of the commits (for a single commit, its subject).
- **Description**: a short summary of what changed and why, a list of the main changes, how it was
  tested (which test tasks ran), and anything the reviewer should look at. Use the repository's
  merge request template from `.gitlab/merge_request_templates/` when there is one.
- No AI attribution anywhere: no "Generated with Claude Code", no Co-Authored-By lines, no links to
  AI tools.
- Enable "delete source branch" when the tool allows it; don't set draft unless the user asked.

## 4. Pipeline

Find the latest pipeline for the branch (or the merge request).

- **Running or pending**: if the session has a way to wait for background work (a monitor or a
  scheduled wake-up), check again in a few minutes; otherwise report the merge request link and the
  pipeline state and stop.
- **Failed**: read the log of each failed job. If the failure comes from the change, fix it, commit
  the fix with git:commit and push. Repeat up to three times. If a job fails for reasons outside the
  change (runner problems, flaky infrastructure, missing CI variables), don't change code: report it.
- **Passed**: done.

## 5. Summary

Report in two or three lines: the merge request link, its target, the pipeline state, and what the
user still has to do (review, merge).
