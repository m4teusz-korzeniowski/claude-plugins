---
name: commit
description: Review the current changes, run the tests relevant to them and split the work into sensible commits that follow the repository's message convention. Run manually as /commit:commit [extra instructions].
disable-model-invocation: true
argument-hint: "[extra instructions]"
---

Turn the finished work in the current checkout into a series of sensible commits. Talk to the user
in their language.

Extra instructions from the user: $ARGUMENTS

## Rules

- Use plain `git add <paths>` and `git commit -m "<message>"`. Never pass flags that skip signing
  or hooks (`--no-gpg-sign` turns off any signing, SSH included, despite its name; `--no-verify`
  skips git hooks), never use `-c` overrides, and never change git config: commit signing (the user
  signs with an SSH key), git hooks and the rest of the user's git setup must apply exactly as when
  they commit by hand.
- No `Co-Authored-By` or any other attribution trailer in commit messages.
- Don't push unless the user asks.
- If a commit fails (signing, a git hook, anything else), stop and report the error. Don't retry
  with different flags.

## 1. Where we are

Run `git rev-parse --show-toplevel` and `git branch --show-current`. Find the default branch with
`git symbolic-ref --short refs/remotes/origin/HEAD` (strip `origin/`). If the current branch is the
default branch or another long-lived branch such as `main` or `develop`, warn the user and ask
whether to commit here anyway.

If the current branch was generated for an agent session (it starts with `claude/` or ends with a
random suffix such as `-9579ae`) and has no upstream yet, propose a new name before committing.
Learn the repository's branch convention from `git branch -a` and the branch names in recent
subjects (for example `departures`, `real-time-parser`: short, kebab-case, no prefix) and name the
branch after the task. Check the name with `git check-ref-format --branch <name>`, make sure it
exists neither locally nor on `origin`, and after the user accepts it run `git branch -m <name>`.
Never rename a branch that has already been pushed.

## 2. Review the changes

Look at `git status --porcelain`, `git diff`, `git diff --cached` and the content of untracked
files. If something is already staged, treat the staged set as part of the plan rather than
committing it blindly.

## 3. Learn the message convention

Read `git log -30 --format='%s%n%b'` and mirror what the repository already does: subject format
(for example `<branch> | <module>: <summary>`), language, tense, length, whether there is a body.
If the history is empty or inconsistent, propose a format and ask.

## 4. Run the relevant tests

Find how the project runs tests: the project's CLAUDE.md or README first, then the build files
(`build.gradle.kts` / `settings.gradle.kts`, `pom.xml`, `package.json`, `Makefile`, `pyproject.toml`
and similar).

Scope the run to what changed:

- Map changed files to the modules or packages that contain them and run only those modules' tests,
  for example `./gradlew :service:test :infrastructure:test`.
- Run the full suite instead when the change touches shared build configuration (root build files,
  version catalog, CI config) or a module that many others depend on (such as `common` or `domain`),
  or when the mapping isn't clear.

Run the tests once, on the complete set of changes, before committing anything. If the project has
no tests, say so and continue. If tests fail, stop: show the failures and don't commit.

## 5. Plan the commits

Split the changes into commits that each make sense on their own, ordered so each one builds on the
previous:

- refactoring separate from new behaviour,
- build, dependency and configuration changes separate from code that uses them, placed before it,
- tests in the same commit as the code they test,
- one logical change per commit, not one file per commit.

The split works at file level. If one file holds changes that belong to two different commits (for
example a class created for one feature and extended for another), say so and propose which commit
the whole file goes to.

Show the plan as a numbered list: for each commit the message and its files. Wait for the user to
accept or adjust it.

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
