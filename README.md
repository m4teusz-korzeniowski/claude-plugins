# claude-plugins

Personal [Claude Code](https://code.claude.com) plugin marketplace `mk-tools`. It holds only what is
useful in any repository: git workflow skills the agent picks up on its own, GitHub project setup
and branch protection, and a GitLab to GitHub migration. Anything specific to one project belongs in that project's `.claude/` or CLAUDE.md.

## Usage

```bash
claude plugin marketplace add git@github.com:m4teusz-korzeniowski/claude-plugins.git
claude plugin install git@mk-tools --scope user
claude plugin install github@mk-tools --scope user
claude plugin install gitlab-to-github@mk-tools --scope user
```

`--scope` decides where the plugin is enabled: `user` for every project in this environment,
`project` for everyone working in the repository (written to its `.claude/settings.json`), `local`
for you in this repository only (`.claude/settings.local.json`). In the desktop app, use **+** →
**Plugins** → **Browse plugins** once the marketplace is added. A newly installed plugin shows up in
the next session.

Each environment has its own `~/.claude`: sessions the desktop app runs in WSL read the WSL one, so
install the marketplace and plugins there (or at project scope), not only on Windows.

### Recommended official plugins

Two plugins from Anthropic's built-in directory `anthropic-plugin-directory` (available without
adding it) help the agent write and test new skills, agents and plugins well:

```bash
claude plugin install skill-creator@anthropic-plugin-directory --scope user
claude plugin install plugin-dev@anthropic-plugin-directory --scope user
```

## Plugins

### `git` - workflow skills

The agent uses these on its own when the task calls for them; each can also be run by hand. They
read the repository's own conventions (branch names, commit messages, test commands) instead of
assuming any.

| Skill | Command | What it does |
|---|---|---|
| `commit` | `/git:commit [instructions]` | Run the relevant tests, fix failures, split the changes into sensible commits that follow the repository's convention, on a task branch |

### `github` - projects and repository settings

| Part | How it starts | What it does |
|---|---|---|
| `new-project` skill | "I have an idea for ...", "does this plan make sense?", "one repository or two?", `/github:new-project [idea]` | Weighs the idea and how the user pictures it against plain criteria: one repository by default, several or an organization only for a named reason, or a part of an existing repository. Recommends a layout and talks it through; once the user decides and approves the plan, creates the repositories (private unless told otherwise), each with a README as its first commit that records what it holds and why. Stack, code and CI are left to work in the new repositories; an organization is created by the user on github.com, since the API can't |
| `projects.py` | run by `new-project` | `inspect` reads the account, its organizations and whether owner and repository names are free; `plan` validates the plan file and its READMEs and shows each request; `apply` creates the missing repositories and commits their READMEs, leaving any repository with commits as it is |
| `protect-branches` skill | "protect main and release branches", `/github:protect-branches [branches or patterns]` | One branch ruleset for the named branches (or suggested ones): no deletion, no force push, changes only through pull requests, the checks that ran on recent pull requests and signed commits when the history is signed; shown as JSON and applied only after approval |
| `rulesets.py` | run by `protect-branches` | `inspect` reads the repository, its rulesets, checks and signatures; `plan` merges the baseline into an existing ruleset, only adding rules, branches and checks; `apply` sends the approved plan |

In rulesets, the `update` rule is never added (it also blocks merging pull requests), and pull requests need no
approvals unless asked for, since nobody can approve their own. Both skills need `gh`, logged in
(`new-project` also with the `read:org` scope, which `gh` has by default).

### `gitlab-to-github` - repository migration

| Part | How it starts | What it does |
|---|---|---|
| `migrate` skill | "move these repositories to GitHub", `/gitlab-to-github:migrate [source] [target]` | Preflight and inventory, one plan to approve, then on its own: create the repositories, push every branch and tag from the local clones (SHAs and signatures unchanged), map settings and branch protection, recreate releases, fix GitLab links in a pull request per repository, repoint local clones, and list what cannot be moved |
| `migration-check` agent | started by `migrate` at the end, or "check the migration" | Read-only audit of the live GitLab, GitHub and local state against the checklist; pass, fail or warn per item with the command that shows it |
| `preflight.py` | run by both, before anything is pushed | Deterministic check of logins and token scopes (GitLab read-only, no GitHub delete scope), SSH to GitHub without prompts, the target owner, signing keys found in the history and verified emails; prints what to fix, guided by [`setup.md`](plugins/gitlab-to-github/skills/migrate/references/setup.md) in a separate session |
| `compare_repo.py` | run by both | Compares refs, default branch and every commit's signature between source and target; signed is read from the commit itself, so it doesn't depend on local git config. A branch the merged content pull request moved ahead passes with `--allow-ahead` |
| `variable_names.py` | run by both | Filters GitLab CI/CD variables down to their names and flags, so values never reach the agent |

[`checklist.md`](plugins/gitlab-to-github/skills/migrate/references/checklist.md) lists everything a
migration covers. GitLab is only read, never changed (the GitLab token can only read); a
repository is never made more visible than it was on GitLab; archiving the old projects stays the
user's decision. No state or report file is written: progress shows in the session, and an
interrupted migration continues from what it finds on GitLab, GitHub and the local clones. Needs `gh` and `glab`, both logged in. The check agent is
read-only by its instructions only: plugin agents can't carry their own hooks.

## No AI attribution

Switch off the default attribution in the user settings, so the agent is not asked to add it:

```json
{
  "attribution": { "commit": "", "pr": "" }
}
```

## Development

```bash
python -m unittest discover -s tests
```

Plugin manifests deliberately have no `version`: Claude Code then treats every commit as a new
version, so `main` reaches every installation on the next update. Work on feature branches and merge
into `main` through a pull request. The [`tests`](.github/workflows/tests.yml) workflow on GitHub
runs the tests on every pull request and push to `main`, on the oldest and the newest Python that
GitHub Actions offers on `ubuntu-latest`.

## License

[MIT](LICENSE)
