# claude-plugins

Personal [Claude Code](https://code.claude.com) plugin marketplace `mk-tools`. It holds only what is
useful in any repository: git workflow skills the agent picks up on its own, and hooks that enforce
the rules it must not break. Anything specific to one project belongs in that project's `.claude/`.

## Usage

```bash
claude plugin marketplace add git@gitlab.com:m4teusz-korzeniowski/claude-plugins.git
claude plugin install git@mk-tools
claude plugin install git-guard@mk-tools
```

In the desktop app, use **+** → **Plugins** → **Browse plugins** once the marketplace is added.

## Plugins

### `git` - workflow skills

The agent uses these on its own when the task calls for them; each can also be run by hand. They
read the repository's own conventions (branch names, commit messages, test commands) instead of
assuming any.

| Skill | Command | What it does |
|---|---|---|
| `new-task` | `/git:new-task [branch-name]` | Put the checkout on a task branch based on the fresh base branch (`develop`, otherwise the default branch); renames branches the agent session generated |
| `commit` | `/git:commit [instructions]` | Run the relevant tests, fix failures, split the changes into sensible commits that follow the repository's convention |
| `mr` | `/git:mr [instructions]` | Push, open or update the GitLab merge request or GitHub pull request, drive CI to green |
| `mr-feedback` | `/git:mr-feedback [instructions]` | Apply review comments in new commits and reply in each discussion |

### `git-guard` - PreToolUse hooks

| Tool calls | Blocks | Asks first |
|---|---|---|
| Bash running `git`, `gh`, `glab` | AI attribution in commit messages and MR/PR text; `--no-verify`, `--no-gpg-sign`; overriding or changing signing, identity, hook or git-guard config; pushes to protected branches; force pushes (`--force-with-lease` is allowed elsewhere); secrets in the changes being committed or pushed | `reset --hard`, `clean -f`, `stash drop/clear`, `branch -D`, discarding `checkout`/`restore` |
| Git hosting MCP tools (GitLab, GitHub) | AI attribution in MR/PR text and comments; commits made through the API (unsigned, no git hooks) | Merging |

Protected branches default to `main`, `master`, `develop` and `release/*`. A repository can set its
own list with `git config git-guard.protectedBranches "main stable/*"` (the agent itself is not
allowed to change it). A line with a false-positive secret can be allowed with a
`secret-guard:allow` comment.

The hooks need Python 3.8+ (`python3`, `python` or `py`). Without a working interpreter they block
the command rather than let it through unchecked.

## No AI attribution

Switch off the default attribution in the user settings too, so the agent is not asked to add it in
the first place (git-guard catches it if it does):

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
into `main` through a merge request; the pipeline runs the tests above.

## License

[MIT](LICENSE)
