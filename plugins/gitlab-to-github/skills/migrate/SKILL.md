---
name: migrate
description: Move GitLab projects or a whole GitLab group to GitHub one to one - full history with commit signatures, branches, tags, default branch, settings, branch protection, releases, links in files and local clones - then verify the result with the migration-check agent. Use when the user asks to move, migrate, copy or transfer repositories from GitLab to GitHub (a GitHub organization or their own account), or to continue or resume such a migration. Also available as /gitlab-to-github:migrate [source] [target].
argument-hint: "[gitlab-group-or-project] [github-owner]"
---

Move the given GitLab projects to GitHub so the result is the same repository: same history and
signatures, same names, equivalent settings. Talk to the user in their language; write everything
that goes into a repository in English.

Arguments (may be empty): $ARGUMENTS

The checklist `${CLAUDE_PLUGIN_ROOT}/skills/migrate/references/checklist.md` lists everything a
migration covers, by ID (P1, G5, S6, ...). Read it first; this file says in what order to do it.

## Rules

- **GitLab is read-only.** Never change, archive, delete or rename anything on GitLab; that is the
  user's call after the migration (checklist A1).
- **Never overwrite on GitHub.** No force pushes, no deleting repositories, branches or tags. If a
  target repository holds history that is not part of the source, stop for that repository.
- **Never more visible than the source.** A private or internal GitLab project becomes a private
  GitHub repository; only a public one is created public, and public from the start, because GitHub
  Free runs push protection (secret scanning at push time) on public repositories only. Making a
  private project public is the user's decision after the migration, never part of it.
- **One approval point.** Agree on what moves where (phase 0, only when not given), collect
  everything (phase 1), show one plan (phase 2), and after the go-ahead work through it without
  further questions. When a repository hits a blocker the plan
  could not foresee (push rejected by push protection or by GitHub's object checks, foreign history
  on the target), mark it `failed` with the details, go on with the next repository,
  and ask about all blockers together at the end.
- Never bypass GitHub push protection, never read the values of CI/CD variables, never skip git
  hooks or signing, never add AI attribution to commits, pull requests or comments.
- Use the existing local clones; don't make throwaway copies (no `git clone --mirror` into a
  temporary directory). A project without a local clone is cloned once, where the user keeps their
  other clones, and stays there.
- Every step checks the current state first and does only what is missing, so the whole skill can
  run again after an interruption.
- **The GitLab remote** of a clone is the remote whose URL points to the project on GitLab, whatever
  its name (`origin` before the migration, `gitlab` after it). Find it with `git remote -v`; never
  assume a name.
- Tools: `glab api` for GitLab (GET only, always `--paginate` and `per_page=100` on lists; GitLab
  returns 20 items otherwise), logged in with a read-only token so GitLab can't be changed; `gh`
  and `gh api` for GitHub, without the `delete_repo` scope; git over SSH with the user's keys. The
  GitLab connector cannot read protected branches, push rules or variables, so `glab` is required.
  Run SSH non-interactively (`GIT_SSH_COMMAND="ssh -o BatchMode=yes"`), so a missing key fails
  instead of waiting for a prompt.
- **Machine setup is not done here.** Keys, `~/.ssh` files, git config, logins and tokens are
  prepared in a separate session, guided by `${CLAUDE_PLUGIN_ROOT}/skills/migrate/references/setup.md`
  (phase 1, step 2).

## Progress and resuming

Write no state or report file anywhere: the migration leaves nothing behind except the migration
itself (repositories on GitHub, their content pull requests, clones and remotes). The session is
the record.

- Show progress in the session's task list: one item per repository, marked as each finishes or
  fails.
- Every step checks the live state before acting, so the live state is the progress. When the skill
  starts and some targets already exist, find out what is done from GitLab, GitHub and the local
  clones (`compare_repo.py`, the settings, releases, remotes) and show "done / remaining" in the
  plan. Decisions from an earlier session are asked again.
- Each item of the checklist ends as **done**, **listed**, **n/a** or **failed**; the summary in
  phase 5 reports them.

## Phase 0 - Inputs

Work out from the arguments and the conversation:

- **Source**: a GitLab group (all its own projects, subgroups included:
  `groups/:id/projects?include_subgroups=true&with_shared=false`) or one or more projects. Archived
  projects and forks are included like any other and called out in the plan.
- **Target owner**: a GitHub organization or the user's account.
- **Names**: the GitLab `path` (not the display `name`). The group's `gitlab-profile` project becomes
  `.github` for an organization, or `<user>/<user>` for a personal account (checklist N8). Subgroups
  are flattened; two projects with the same path in different subgroups are a conflict to resolve
  in the plan.
- **Local clones**: find them by remote URL in the directories where the user keeps projects,
  starting with the working directory and its siblings. For projects with no local clone, propose
  where to clone them in the same question: next to the existing clones, or
  `~/projects/<group path>/` when there are none. They are cloned once, with a plain
  `git clone <GitLab SSH URL>`, and stay there as the user's working clones.

When the source or the target is not given (the skill was started bare, or with "move my repos to
GitHub"), don't ask an open question: propose, and keep the proposal as small as the context
allows. **The default scope comes from where the session runs**, never "everything":

- the working directory is a clone of a GitLab project: that project;
- the working directory holds clones of projects from one GitLab group (a workspace): that group;
- anything else: no default; list the groups and projects and ask which ones.

Read what the user has (read-only): on GitLab the groups they own
(`glab api --paginate "groups?min_access_level=50&per_page=100"`) and their personal projects
(`glab api --paginate "users/<username>/projects?per_page=100"`); on GitHub the organizations they
administer (`gh api --paginate user/memberships/orgs`, role `admin`) and their personal account
(`gh api user`). Without logins, use what is readable (public projects, the local clones).

Then ask once, in a few lines: the proposed source and its target (a project of a personal
namespace to the personal account, a group to the organization with the same or a similar name, or
"create an organization first" when there is none: organizations can only be created on
github.com), where missing clones go, and one line naming the rest of what is on GitLab
("also on GitLab: ...") without mapping it. When the scope holds several projects and nothing has
been migrated yet, suggest the smallest one with a local clone as the pilot. This is the only
question before the plan; everything else is decided by the plan.

**Before asking, run the preflight** (phase 1, step 2) on the clones already there, with `--owner`
when the target is known. It is read-only and takes seconds. If it fails, the same message also
shows its result and the setup: offer to start the setup as a separate session or task when the
client can (with the filled-in prompt from the setup guide), and otherwise print the filled-in
prompt in a code block to paste into a new session. The user can then do the setup while thinking
about the mapping; the migration itself goes on only once the preflight passes.

## Phase 1 - Preflight and inventory (read-only)

1. Clone the projects that have no local clone yet (as agreed in phase 0), and in each clone fetch
   from the GitLab remote without touching local tags. Branches:
   `git fetch --prune --no-tags <gitlab-remote> 'refs/heads/*:refs/remotes/<gitlab-remote>/*'`.
   Tags, only when `git ls-remote --tags <gitlab-remote>` lists any: fetch their objects by SHA,
   `git fetch --no-tags <gitlab-remote> <tag-sha> ...` with the SHAs of the lines without `^{}`
   (a pattern refspec needs a destination, and a destination would create local refs; by SHA the
   objects land in the object store and `FETCH_HEAD` only).
2. Run the preflight (P1-P4, P6), deterministic and read-only:
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/preflight.py --owner <owner> --repo <clone> ... [--email <email> ...] [--signing-key <key> ...]`
   (`--signing-key` for a key that signs commits for GitHub remotes only, see the setup guide). On
   **FAIL**, stop the migration here: show the output to the user with the
   setup prompt from `${CLAUDE_PLUGIN_ROOT}/skills/migrate/references/setup.md` filled in (absolute
   paths, owner, clones, the failing lines), and say that running this skill again after the setup
   continues from here. Don't fix any of it in this session.
3. Inventory every source project through the GitLab API: `projects/:id?statistics=true`,
   `protected_branches`, `push_rule` (404 on GitLab Free means n/a), `releases`,
   `pipeline_schedules`, `hooks`, `deploy_keys`, `members`, `merge_requests?state=opened`,
   `issues?state=opened`, `registry/repositories`; for a group also `groups/:id` and its `members`.
   CI/CD variables come back with their values, so always pipe them through the filter and never
   print the raw response:
   `glab api --paginate "projects/:id/variables?per_page=100" | python3 ${CLAUDE_PLUGIN_ROOT}/scripts/variable_names.py`
   (the same for `groups/:id/variables`).
4. Find the content changes (C1-C7):
   `git grep -niIE 'gitlab\.com|gitlab-ci|registry\.gitlab|merge request|\bMRs?\b|glab' <gitlab-remote>/<default>`,
   plus the template, CODEOWNERS and badge locations.
5. Record the state of every local clone (P9): `git status --porcelain`, `git worktree list`,
   branches with unpushed commits. Unpushed work is pushed to GitLab first only if the user says so
   in the plan; otherwise it stays local and is listed.

## Phase 2 - The plan (the approval point)

Preflight is a hard gate: the user's signing keys and emails must be on GitHub **before the first
push**, because GitHub records a commit's verification when it is pushed. The plan is only made
once preflight passes; after the go-ahead run it once more before the first push.

Show the plan to the user in short form:

- the repository mapping (GitLab path → GitHub `owner/name`, visibility per the rule above), in the
  order of migration:
  the smallest and simplest first, so a problem shows early;
- the settings mapping per repository (S1-S7), with everything GitHub cannot match called out:
  `internal` visibility, semi-linear history, `ff` merges (GitHub's rebase merge rewrites commits and
  drops the user's signatures), protection that GitHub Free lacks for private repositories, topics
  and descriptions that need normalising;
- what will be recreated (releases, without their original dates; the profile repository) and what
  will only be listed (N2-N7, N9);
- the content changes per repository (C1-C5) and the proposed rule changes (C6), quoted;
- the changes to local clones (L1-L3).

Wait for the go-ahead. Changes the user asks for go into the plan before starting.

## Phase 3 - Migrate, repository by repository

For each repository in the plan's order:

1. **Create** the target if it does not exist:
   `gh repo create <owner>/<name> --<visibility> --description "<description>" --disable-wiki`
   (keep the wiki when S5 says so), then confirm with `gh repo view <owner>/<name> --json visibility`
   that it is not more visible than the GitLab project. If it exists (P5): empty, or every ref it has points to a source
   commit or one of its ancestors, means an interrupted run; continue. Anything else: `failed`.
2. **Push the history** from the local clone, through a remote named `github`
   (`git remote add github git@github.com:<owner>/<name>.git` if missing). Push exactly the SHAs the
   GitLab remote has, taken from `git ls-remote <gitlab-remote>` (skip the `^{}` lines), never
   local refs and never `--mirror`:
   `git push github <sha>:refs/heads/<branch> ... <tag-sha>:refs/tags/<tag> ...`, several refspecs
   per call; pushes beyond 2 GB go in several calls, oldest branches first. Nothing here needs force:
   a rejected non-fast-forward means foreign history, `failed`. For LFS:
   `git lfs fetch --all <gitlab-remote>` and `git lfs push --all github`. A push-protection or
   object-check rejection: record GitHub's message (commit, path, secret type) and mark `failed`.
3. **Settings**: the default branch first (`gh repo edit <owner>/<name> --default-branch <b>`), then
   S2-S5 with `gh repo edit` and `gh api -X PATCH repos/<owner>/<name>` (`allow_merge_commit`,
   `allow_squash_merge`, `allow_rebase_merge`, `delete_branch_on_merge`, `has_issues`, `has_wiki`,
   `has_projects`, `has_discussions`, `homepage`), topics normalised to lowercase and hyphens with
   `gh repo edit --add-topic`. Protection (S6) as one ruleset that also covers wildcard branches:
   `gh api -X POST repos/<owner>/<name>/rulesets --input -` with
   `{"name": "protected-branches", "target": "branch", "enforcement": "active", "conditions":
   {"ref_name": {"include": ["refs/heads/<branch or pattern>", ...], "exclude": []}}, "rules":
   [{"type": "deletion"}, {"type": "non_fast_forward"}, ...]}`, adding
   `{"type": "pull_request", "parameters": {"required_approving_review_count": 0,
   "dismiss_stale_reviews_on_push": false, "require_code_owner_review": false,
   "require_last_push_approval": false, "required_review_thread_resolution": false}}` where GitLab
   allowed no direct pushes and `{"type": "required_signatures"}` where it rejected unsigned
   commits. Check `gh api repos/<owner>/<name>/rulesets` first. When GitHub answers that the plan
   does not include rulesets (private repositories on Free), mark S6 as **listed**.
4. **Releases** (N1), oldest first: skip a tag that `gh release view <tag> -R <owner>/<name>`
   already finds, otherwise
   `gh release create <tag> -R <owner>/<name> --verify-tag --title "<name>" --notes-file <file> --latest=false`,
   and `--latest` only for GitLab's newest release. Notes are the GitLab description plus the asset
   links; relative `/uploads/...` links don't work on GitHub, so list them.
5. **Verify the git data**: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/compare_repo.py --repo <local
   clone> --source <GitLab URL> --target <owner>/<name> --email <each of the user's emails>`. It
   compares refs, the default branch and every commit's signature (G1-G5) and exits non-zero on a
   mismatch. When it runs again after the content pull request of step 6 is merged (a resumed run),
   add `--allow-ahead <default branch>`. A signed commit of the user's that is not Verified means P4 was not met: fix P4, then
   report the affected commits (re-pushing does not change GitHub's record). Warnings about other
   people's signatures go on the user list.
6. **Content changes** (C1-C6 as approved) on a task branch from the default branch, named and
   committed by the repository's own conventions (its `CLAUDE.md`, `git log`), pushed to `github`,
   with a pull request on GitHub. Merge it when the repository's rules allow the agent to merge
   (pipeline green, or verified locally where no CI runs on GitHub yet); otherwise leave it for the
   user and say so. For the profile repository this pull request moves `README.md` to
   `profile/README.md` (for an organization's `.github`).
7. **Local clones** (L1-L3), only once steps 2-5 are done for this repository:
   `git remote rename origin gitlab` (when `origin` is the GitLab remote),
   `git remote rename github origin`, `git fetch origin`, then for each local branch whose
   `branch.<name>.remote` is now `gitlab`: `git branch --set-upstream-to=origin/<name> <name>` when
   `origin/<name>` exists. Compare `git status --porcelain` and `git worktree list` with the state
   recorded in phase 1.
8. Mark the repository in the task list and move on to the next one.

## Phase 4 - Independent check

When every repository is through phase 3, start the `migration-check` agent. Give it, in the prompt:
the absolute path of the checklist, the absolute path of `compare_repo.py`
(`${CLAUDE_PLUGIN_ROOT}/scripts/compare_repo.py`), the source group or projects, the target owner,
the local clone paths, the user's emails, the approved plan with its exceptions, the branches of
the content pull requests, the items marked **listed**, and the state of each clone recorded in
phase 1. Don't tell it what you expect to
find.

Fix every **fail** it reports, then run the agent again; up to three rounds. Treat its **warn**
items as candidates for the user list.

## Phase 5 - Summary

Report to the user:

- per repository: the GitHub URL, the result of `compare_repo.py` (refs, signatures verified /
  unsigned), the content pull request and whether it is merged;
- every repository marked `failed`, with GitHub's message and the options, as the questions left;
- everything **listed**, grouped by what the user has to do: manual settings, CI step inputs (S7,
  N2, N5, C2, C3), items not migrated (N3, N4, N6, N7, N9);
- the A items from the checklist, A1 (archiving on GitLab) first, as the user's decisions.
