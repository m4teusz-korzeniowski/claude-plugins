# GitLab to GitHub migration checklist

The single list of what a migration covers. The `migrate` skill works through it and the
`migration-check` agent verifies it; both refer to items by their ID. Every item ends in one of three
states in the final summary: **done** (verified on the live systems), **listed** (cannot be moved
automatically, written down for the user with links) or **n/a** (the source does not use it).

## P - Preflight (read-only, before the plan)

`scripts/preflight.py` checks P1-P4 and P6 deterministically; `references/setup.md` says how to fix what it
reports, in a separate session.

| ID | Check |
|---|---|
| P1 | `git` works; `gh` is installed and authenticated (`gh auth status`) with the scopes `repo`, `workflow`, `read:org`, `user`, `admin:public_key`, `admin:ssh_signing_key`; `gh` has no `delete_repo` scope; `glab` is installed and logged in with a personal access token limited to read scopes (`read_api`, `read_repository`), so nothing can change GitLab; the GitLab connector cannot read protected branches, push rules or variables |
| P2 | The target owner exists: an organization the user administers (`gh api user/memberships/orgs/<org>` shows `role: admin`, `state: active`) or the user's own account |
| P3 | `ssh -o BatchMode=yes -T git@github.com` authenticates as the user without a prompt (exit code 1 with the greeting is success): GitHub's host keys are in `known_hosts` and the key for GitHub is usable without a prompt |
| P4 | **Hard gate before the first push.** Every key that signed the user's commits (read from the signatures in the source history), the current `user.signingkey` and any key that signs for GitHub remotes only is registered on GitHub as a **signing** key (`gh api user/ssh_signing_keys`), and every committer email of the user's signed commits is a verified email on the GitHub account (`gh api user/emails`). GitHub records a commit's verification when it is pushed |
| P5 | Each target repository name is free, or the existing repository is empty, or every ref it has points to a source commit or an ancestor of one (an interrupted run that a fast-forward push completes) |
| P6 | No blob over 100 MB anywhere in history; note blobs over 50 MB and repositories over 1 GB |
| P7 | Git LFS: whether the project uses it (`lfs_enabled` and `statistics.lfs_objects_size`, `.gitattributes` with `filter=lfs`); if it does, `git lfs` is installed |
| P8 | Submodules (`.gitmodules`) pointing at GitLab |
| P9 | Every local clone of the source: path, remotes, worktrees, uncommitted or unpushed work |

## G - Git data (per repository)

| ID | Check |
|---|---|
| G1 | Every source branch exists on the target with the same SHA; the base branch of a merged content pull request may be ahead, with the source tip as its ancestor |
| G2 | Every source tag exists on the target with the same object: annotated and signed tags stay annotated and signed |
| G3 | The target has no other branches or tags, apart from branches the migration itself opened pull requests from |
| G4 | The default branch is the same |
| G5 | Every signed commit (a `gpgsig` header in the commit object) whose committer email is the user's shows **Verified** on GitHub; signed commits of other people that GitHub doesn't verify are warnings; unsigned commits are counted (they were unsigned in the source too). Commits reachable only from tags count too |
| G6 | LFS objects are present on the target (only when P7 found LFS) |

## S - Repository settings (per repository)

| ID | GitLab source | GitHub target |
|---|---|---|
| S1 | `visibility` | Never more visible than the source: `public` stays `public` (created public, so push protection scans the push), `private` and `internal` become `private`. Opening a repository up later is the user's decision |
| S2 | `description`, `topics`, homepage/website if set | `description` (GitHub keeps about 350 characters), topics (lowercase letters, digits and hyphens only, so normalised in the plan), `homepage` |
| S3 | `merge_method` (`merge`, `rebase_merge`, `ff`), `squash_option` | `allow_merge_commit`, `allow_rebase_merge`, `allow_squash_merge`: `merge` and `rebase_merge` allow merge commits, `ff` allows rebase merging; squashing is allowed unless `squash_option` is `never`. GitHub has no semi-linear history, and its rebase merge recreates the commits, which drops the user's own signatures: say both in the plan |
| S4 | `remove_source_branch_after_merge` | `delete_branch_on_merge` |
| S5 | Issues and wiki access levels | `has_issues`, `has_wiki` only when used on GitLab; `has_projects` and `has_discussions` off |
| S6 | Protected branches including wildcards (who may push and merge, `allow_force_push`), push rule `reject_unsigned_commits` (`push_rule` answers 404 or null on GitLab Free: n/a) | One ruleset over the same branch names and patterns: no deletion or force pushes, pull request required where GitLab allowed no direct pushes, signed commits required where GitLab rejected unsigned ones. GitHub Free offers no rulesets or branch protection for **private** repositories: then it is **listed**, never silently dropped |
| S7 | `only_allow_merge_if_pipeline_succeeds` | Required status checks exist only once CI runs on GitHub: **listed** for the CI step |

## N - What git does not carry (per repository and group)

| ID | Item | Handling |
|---|---|---|
| N1 | Releases | Recreated as GitHub releases on the same tag with the same name and notes, oldest first, the newest marked latest; asset links copied into the notes. The original dates are lost; relative `/uploads/` links are **listed** |
| N2 | CI/CD variables (project and group) | **Listed**: key, protected, masked, environment scope. Values are never read |
| N3 | Webhooks, deploy keys, integrations | **Listed** |
| N4 | Container registry images, packages | **Listed** with their paths |
| N5 | Pipeline schedules | **Listed** (they become scheduled workflows in the CI step) |
| N6 | Open merge requests, open issues, labels, milestones | **Listed** with links; not recreated unless the user asks in the plan |
| N7 | Wiki pages, Pages site, snippets | **Listed** |
| N8 | Group: description, avatar, README project `gitlab-profile`, group variables and runners | The `gitlab-profile` project becomes the organization's `.github` repository, its `README.md` moved to `profile/README.md` (shown on the organization page only while `.github` is public); on a personal account it becomes `<user>/<user>` with `README.md` at the root. The rest **listed** |
| N9 | Project and group members with their access levels | **Listed**: who needs an invitation to the organization or repository, and with which role |

## C - Content changes (one pull request per repository)

| ID | Change |
|---|---|
| C1 | Links to every migrated project (`gitlab.com/<group>/<project>`, SSH and HTTPS clone URLs) point to the target, with `/-/blob/` and `/-/tree/` becoming `/blob/` and `/tree/`; links to merge requests, issues and pipelines stay on GitLab |
| C2 | GitLab badges (pipeline, coverage) removed, listed for the CI step |
| C3 | Images and packages referenced from `registry.gitlab.com`: **listed** for the CI step, not changed |
| C4 | `.gitlab/merge_request_templates/*` becomes `.github/pull_request_template.md` (or `.github/PULL_REQUEST_TEMPLATE/` for several); issue templates likewise |
| C5 | `CODEOWNERS` from `.gitlab/` or `docs/` moves to `.github/CODEOWNERS`; GitLab sections (`[Section]`) are rewritten as plain rules |
| C6 | Agent and contributor rules (`CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING.md`, skills) that name GitLab, merge requests, `glab` or `.gitlab-ci.yml`: the changes are proposed in the plan, since the rules are the user's decision |
| C7 | `.gitlab-ci.yml` stays as it is until the CI step |

## L - Local clones

| ID | Check |
|---|---|
| L1 | `origin` points to the target; the old remote is kept as `gitlab`; `git fetch origin` works |
| L2 | Every local branch that tracked the old remote tracks `origin/<branch>` |
| L3 | Worktrees still work, and `git status` shows the same uncommitted work as before the migration |

## A - After the migration (for the user)

| ID | Item |
|---|---|
| A1 | Archive the GitLab projects, and optionally put "Moved to <GitHub URL>" in their descriptions: the user's decision, never done by the migration |
| A2 | Move CI to GitHub Actions: a separate task, fed by the S7, N2, N5, C2 and C3 lists |
| A3 | Update references outside the migrated repositories: clones on other machines, plugin marketplace URLs, bookmarks, deploy configuration that pulls from GitLab |
| A4 | Install the Claude GitHub App on the organization if cloud sessions should reach the repositories |
