---
name: commit
description: Turn finished work in a git repository into a series of sensible, tested commits that follow the repository's message convention. Use whenever a coding task (or a logical part of it) is done and the changes should be committed, before pushing or opening a merge request, or when the user asks to commit. Also available as /git:commit [extra instructions].
argument-hint: "[extra instructions]"
---

Turn the finished work in the current checkout into a series of sensible commits. Work on your own:
don't wait for approval of the commit plan unless the user asked to review it. Talk to the user in
their language.

Extra instructions from the user (may be empty): $ARGUMENTS

## Rules

- Use plain `git add <paths>` and `git commit -m "<message>"`. Never pass flags that skip signing
  or hooks (`--no-gpg-sign` turns off any signing, SSH included, despite its name; `--no-verify`
  skips git hooks), never use `-c` overrides, and never change git config: commit signing, git hooks
  and the rest of the user's git setup must apply exactly as when they commit by hand.
- No `Co-Authored-By` or any other attribution trailer, and no mention of AI tools, in commit
  messages.
- Don't push unless the user asked for it.
- If a commit fails because of signing, stop and report the error; the user has to fix their setup.
  If a git hook rejects the commit, fix what it reports and try again; never work around the hook.

## 1. Where we are

Run `git rev-parse --show-toplevel` and `git branch --show-current`.

- On a long-lived branch (`main`, `master`, `develop`, `release/*`), commit there only if the user
  asked for it or the repository clearly works that way (recent history is direct commits rather
  than merges). Otherwise move the changes to a task branch first:
  `git switch -c <name> origin/<base> --no-track` (uncommitted changes come along), where `<base>`
  is `develop` when `origin/develop` exists, otherwise the default branch.
- If the current branch is agent-generated (a tool prefix such as `claude/` or `wip/` with a random
  name, or a random suffix such as `-9579ae`) and has no upstream yet, rename it with
  `git branch -m <name>` before committing. Never rename a branch that has already been pushed.
- Name task branches after the task, following the repository's convention (look at
  `git branch -a --sort=-committerdate | head -20` and its CLAUDE.md); without one, use kebab-case.

## 2. Review the changes

Look at `git status --porcelain`, `git diff`, `git diff --cached` and the content of untracked
files. If something is already staged, treat the staged set as part of the plan rather than
committing it blindly. Leave out files that clearly don't belong to the task (local scratch files,
build output that should be ignored) and mention them in the summary.

## 3. Learn the message convention

Read `git log -30 --format='%s%n%b'` and mirror what the repository already does: subject format
(Conventional Commits such as `feat(api): ...`, an area prefix, a ticket number, the branch name),
language, tense, length, whether there is a body.
If the history is empty or inconsistent, use `<area>: <summary>` in English, imperative mood.

## 4. Run the relevant tests

Find how the project runs tests: the project's CLAUDE.md or README first, then the build files
(Gradle, Maven, `package.json`, `Makefile`, `pyproject.toml`, `go.mod`, `Cargo.toml` and similar)
and the CI configuration.

Scope the run to what changed:

- In a multi-module project, map changed files to the modules or packages that contain them and run
  only those modules' tests.
- Run the full suite instead when the change touches shared build or CI configuration or a module
  that many others depend on, or when the mapping isn't clear.

Run the tests once, on the complete set of changes, before committing anything. If the project has
no tests, say so and continue.

If tests fail because of the changes, fix them and run the tests again, up to three rounds. If they
still fail, or the failure has nothing to do with the changes (a broken test on the base branch, a
missing local service), stop: report the failures and don't commit.

## 5. Plan the commits

Split the changes into commits that each make sense on their own, ordered so each one builds on the
previous:

- refactoring separate from new behaviour,
- build, dependency and configuration changes separate from code that uses them, placed before it,
- tests in the same commit as the code they test,
- one logical change per commit, not one file per commit.

The split works at file level. If one file holds changes that belong to two different commits, put
the whole file in the commit it matters most to.

Show the plan briefly (message and files per commit) and go on. Wait for the user only if they asked
to review the plan.

## 6. Commit

For each planned commit, stage exactly its files and commit:

```bash
git add <files>
git commit -m "<subject>" [-m "<body>"]
```

Check `git status` between commits so nothing outside the plan gets in.

## 7. Summary

Show the new commits with `git log --show-signature --format='%h %s' -n <number-of-new-commits>`
and report for each one whether git printed a good signature. Mention anything left uncommitted.
