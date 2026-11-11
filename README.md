# claude-plugins

Personal [Claude Code](https://code.claude.com) plugin marketplace `mk-tools`, built for an agentic
workflow: the agent picks up the skills on its own, and the hooks enforce the rules it must not
break.

## Usage

```bash
claude plugin marketplace add git@gitlab.com:m4teusz-korzeniowski/claude-plugins.git
claude plugin install git@mk-tools
claude plugin install git-guard@mk-tools
claude plugin install dev-env@mk-tools
```

Install the same plugins in every environment you run Claude Code in (for example Windows and WSL):
each has its own `~/.claude`, but the plugins come from this repository, which stays the single
source of truth.

## Plugins

### `git` - workflow skills

The agent uses these on its own when the task calls for them; each can also be run by hand.

| Skill | Command | What it does |
|---|---|---|
| `new-task` | `/git:new-task [branch-name]` | Put the checkout on a task branch based on the fresh base branch (`develop`, otherwise the default branch); renames agent-generated `claude/...` branches |
| `commit` | `/git:commit [instructions]` | Run the relevant tests, fix failures, split the changes into sensible commits that follow the repository's convention |
| `mr` | `/git:mr [instructions]` | Push, open or update the GitLab merge request into the base branch, drive the pipeline to green |
| `mr-feedback` | `/git:mr-feedback [instructions]` | Apply review comments in new commits and reply in each discussion |

### `git-guard` - hooks, always on

| Hook | Behaviour |
|---|---|
| SessionStart | Adds the workflow rules (no attribution, task branches, definition of done) and the repository's state to the session's context |
| PreToolUse on `git`, `gh`, `glab` | **Blocks**: AI attribution in commit messages and merge requests; `--no-verify`, `--no-gpg-sign`, overrides or changes of signing, identity and hook config; commits on and pushes to protected branches; force pushes (`--force-with-lease` is allowed on task branches); secrets in the changes being committed or pushed. **Asks** before `reset --hard`, `clean -f`, `stash drop/clear`, `branch -D`, discarding `checkout`/`restore` |
| PreToolUse on Git hosting MCP tools | **Blocks** AI attribution in merge request text and comments, and commits made through the API (unsigned, no git hooks). **Asks** before merging |
| Stop | Reminds the agent once when the changes it made are left uncommitted |

Protected branches default to `main`, `master`, `develop` and `release/*`. A repository can set its
own list with `git config git-guard.protectedBranches "main stable/*"` (the agent itself is not
allowed to change it). A line with a false-positive secret can be allowed with a
`secret-guard:allow` comment.

The hooks need Python 3.8+ (`python3`, `python` or `py`). Without a working interpreter, the
PreToolUse hooks block the command rather than let it through unchecked.

### `dev-env` - local environment

| Skill | Command | What it does |
|---|---|---|
| `pg-up` | `/dev-env:pg-up` | Create or start a per-project Postgres container (Docker or Podman), parameters taken from the project's config |
| `ssh-signing` | `/dev-env:ssh-signing` | Guided switch from GPG to SSH commit signing (manual only) |

## No AI attribution

The user-level settings in every environment should also switch off the default attribution, so
the agent is not asked to add it in the first place (git-guard catches it if it does):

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
version, so `main` reaches every environment on the next update. Work on feature branches and merge
into `main` through a merge request; the pipeline runs the tests above.

## License

[MIT](LICENSE)
