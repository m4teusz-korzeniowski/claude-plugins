---
name: new-task
description: Start a new task in the current repository - check for uncommitted changes, update the default branch and create a new task branch from it. Run manually as /new-task:new-task [branch-name].
disable-model-invocation: true
argument-hint: "[branch-name]"
---

Prepare the current repository for a single new task. Work in the current checkout: no worktrees,
no parallel tasks. Talk to the user in their language.

Requested branch name: $ARGUMENTS

## 1. Where we are

Run `git rev-parse --show-toplevel` and `git branch --show-current`. If this is not a git
repository, stop and say so. Tell the user the directory and the current branch.

## 2. Uncommitted changes

Run `git status --porcelain`. If it prints anything, stop and show a short summary of the changes,
then ask the user which option to take:

- **WIP commit** on the current branch (`git add -A && git commit -m "WIP: <short description>"`),
- **stash** with a descriptive message (`git stash push -u -m "new-task: <current-branch> <date>"`),
- **cancel** and leave everything as it is.

Never discard changes and never stash or commit without the user's choice.

## 3. Update the default branch

Find the default branch with `git symbolic-ref --short refs/remotes/origin/HEAD` and strip the
`origin/` prefix. If that fails, run `git remote set-head origin --auto` and try again; if it still
fails, ask the user which branch is the base.

Then run:

```bash
git fetch --prune origin
git switch <default-branch>
git pull --ff-only
```

If `pull --ff-only` fails (the local default branch has diverged), stop and report it. Don't merge,
rebase or reset on your own.

## 4. Branch name

If a name was given above, use it. Otherwise ask the user for a short task description and propose
a kebab-case name. Follow the repository's existing convention: look at
`git branch -a --sort=-committerdate | head -20` and mirror the prefix style used there (or no
prefix, if branches have none).

Check the name with `git check-ref-format --branch <name>`. If the branch already exists locally
or on `origin`, ask whether to switch to it or pick another name.

## 5. Create the branch

```bash
git switch -c <branch-name>
```

Don't push the branch unless the user asks.

## 6. Summary

Report in one or two lines: the directory, the new branch, and the base it came from as the short
commit hash with its subject (`git log -1 --format='%h %s' <default-branch>`).
