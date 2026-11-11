---
name: new-task
description: Start a coding task in a git repository on a properly named task branch based on the up-to-date base branch (develop when it exists, otherwise the default branch). Use before making the first change for a new task, when the session runs on the default branch or on a branch the agent session generated (such as claude/... or wip/... with a random name), or when the user asks to start a new task or branch. Also available as /git:new-task [branch-name].
argument-hint: "[branch-name]"
---

Put the current checkout on a task branch that starts from the up-to-date base branch. Work on your
own: ask the user only where this skill says so. Talk to the user in their language.

Requested branch name (may be empty): $ARGUMENTS

## 1. Where we are

Run `git rev-parse --show-toplevel`, `git branch --show-current` and `git status --porcelain`. If
this is not a git repository, stop: there is nothing to do.

Find the base branch: `develop` when `git rev-parse --verify --quiet refs/remotes/origin/develop`
succeeds, otherwise the default branch from `git symbolic-ref --short refs/remotes/origin/HEAD`
(strip `origin/`; if that fails, run `git remote set-head origin --auto` and try again). Then run
`git fetch --prune origin`.

The session runs in a linked worktree when `git rev-parse --git-dir` and
`git rev-parse --git-common-dir` differ. The base branch is then usually checked out in another
worktree, so never switch to it here: work with `origin/<base>` instead.

## 2. Already on a task branch?

A branch is **agent-generated** when the agent session named it rather than someone naming it for
the task: a tool prefix such as `claude/` or `wip/` followed by a random name (`claude/loving-goldstine`),
or a name ending in a random suffix such as `-9579ae`.

If the current branch is neither long-lived (`main`, `master`, `develop`, `release/*`) nor
agent-generated, the task
probably continues work that already started. Keep it, say so in one line and stop, unless the user
asked for a new branch.

## 3. Uncommitted changes

If `git status --porcelain` printed anything on a long-lived branch, these are most likely the
user's own changes. Ask once whether to move them to the new task branch (they come along with
`git switch -c`), stash them (`git stash push -u -m "new-task: <branch> <date>"`) or stop. Never
discard them.

On an agent-generated branch with uncommitted changes, the changes belong to this session: keep them
and carry on.

## 4. Branch name

Use the requested name if there is one. Otherwise derive it from the task yourself, without asking:
learn the convention from `git branch -a --sort=-committerdate | head -20` and the branch names in
recent merge request titles or commit subjects (`git log -30 --format=%s`), then mirror it (prefix
style or no prefix, kebab-case, length). Check the name with `git check-ref-format --branch <name>`
and make sure it exists neither locally nor on `origin`; if it does, pick another.

## 5. Create the branch

- **On an agent-generated branch with no commits of its own** (`git rev-list --count origin/<base>..HEAD`
  prints 0): `git branch -m <name>`, then `git merge --ff-only origin/<base>` to start from the
  latest base. Uncommitted changes stay in place.
- **On an agent-generated branch that already has commits**: only `git branch -m <name>`. Never
  rename a branch that has already been pushed (`git rev-parse --abbrev-ref @{upstream}` succeeds).
- **Otherwise**: `git switch -c <name> origin/<base> --no-track`. If the local base branch exists and
  is not checked out anywhere, also fast-forward it: `git fetch origin <base>:<base>` (skip on
  failure).

Don't push the branch here; git:mr pushes it when the work is ready.

## 6. Summary

Report in one line: the new branch and the base it starts from as the short hash with its subject
(`git log -1 --format='%h %s' origin/<base>`).
