---
name: protect-branches
description: Protect long-lived branches of a GitHub repository (main, develop, release/*) with one branch ruleset - no deletion, no force push, changes only through pull requests, plus required checks and signed commits where they fit - shown as JSON and applied only after the user approves. Use when the user asks to protect, lock down or set rules for branches on GitHub, to block direct pushes, to require CI checks or signed commits before merging, or to add a check to an existing ruleset. Also available as /github:protect-branches [branches or patterns].
argument-hint: "[branches or patterns]"
---

Set up branch protection on GitHub as one branch ruleset, through
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/rulesets.py`. Talk to the user in their language. Nothing is
written to GitHub before the user approves the JSON.

Branches from the user (may be empty): $ARGUMENTS

## Rules

- Rules, branches and required checks are only added. Never remove a rule, a branch, a check or a
  bypass actor, never change enforcement and never delete a ruleset unless the user asks for that
  exact change.
- Never add the `update` rule ("Restrict updates"): it also blocks merging pull requests. Direct
  pushes are blocked by `pull_request`.
- `pull_request` asks for no approvals. Add approvals only when the user asks and other people can
  review: nobody can approve their own pull request, so the owner of a one-person repository could
  not merge anything.
- Show exactly the JSON that will be sent, and send that plan file, not a new one.

## 1. Repository

Use the repository the user names (`owner/name`), otherwise the current checkout's:
`gh repo view --json nameWithOwner --jq .nameWithOwner`. Then run
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/rulesets.py inspect <owner/name>` (read-only). It prints the
default branch, visibility, suggested branches, the branch rulesets that apply, the checks that ran
on the last pull requests and a signature sample of the default branch.

When `gh` is not logged in or lacks access, stop and say what `gh auth status` shows.

## 2. Branches

Take the branches or patterns from the arguments (`main`, `develop`, `release/**`; a pattern covers
branches created later). Without arguments, ask, offering `suggested_branches` from `inspect`: the
default branch, branches existing rulesets already cover, and common long-lived names found in the
repository.

## 3. Rules

The baseline needs no question: `deletion`, `non_fast_forward` and `pull_request` without required
approvals. Decide the two others from `inspect`:

- **Required checks**: propose the checks in `checks` whose conclusion is `success`. They ran on a
  pull request, so they will report on the next ones too; the script refuses a check that did not
  (a required check that never reports blocks every merge). Each check is bound to the app that
  reported it (`integration_id`), so nothing else can pass it. With a matrix, every job is its own
  check. Without any checks, say that the repository has no CI on pull requests and leave the rule
  out.
- **Signed commits**: propose them when the recent commits in `signatures` are Verified. The rule
  checks only commits pushed after it is added, so old unsigned commits, such as merges made by
  another host, don't matter. When recent commits of the people who push are unsigned, ask: with
  the rule on, their pushes and squash merges of pull requests with unsigned commits are rejected.

Anything else the user asks for (linear history, merge queue, `creation` for release branches,
file rules) goes in only on request; add it to the plan file by hand and say so.

When a ruleset named `protected-branches` exists, the plan updates it; to update another one, pass
`--ruleset-id <id>` from `inspect`. Rulesets of an organization can't be changed from a repository;
mention them if they already cover the branches.

## 4. Plan and approval

```bash
plan_file=$(mktemp)
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/rulesets.py plan <owner/name> --branch <branch> [--branch ...] \
  [--check "<check name>" ...] [--signatures] [--ruleset-id <id>] --out "$plan_file"
```

Show the user `body` as JSON, the `changes` list and every entry of `warnings` (an `update` rule,
required approvals, a disabled ruleset, a kept bypass list), say whether it creates a new ruleset or
updates the one with `ruleset_id`, and wait for approval. If the user changes something, plan again.

## 5. Apply and check

After approval: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/rulesets.py apply <owner/name> --file
"$plan_file"`, then `rm -f "$plan_file"`. The script prints the ruleset as GitHub stored it;
compare it with the approved body and report the ruleset's id and its rules.

If GitHub refuses the ruleset, report its message. A private repository on GitHub Free has no
rulesets (the fix is GitHub Pro or a public repository, the user's decision); a rule the plan does
not offer is named in the message.
