# claude-plugins

Personal [Claude Code](https://code.claude.com) plugin marketplace `mk-tools`. It holds only what is
useful in any repository: git workflow skills the agent picks up on its own. Anything specific to
one project belongs in that project's `.claude/` or CLAUDE.md.

## Usage

```bash
claude plugin marketplace add git@gitlab.com:m4teusz-korzeniowski/claude-plugins.git
claude plugin install git@mk-tools --scope user
```

`--scope` decides where the plugin is enabled: `user` for every project in this environment,
`project` for everyone working in the repository (written to its `.claude/settings.json`), `local`
for you in this repository only (`.claude/settings.local.json`). In the desktop app, use **+** →
**Plugins** → **Browse plugins** once the marketplace is added. A newly installed plugin shows up in
the next session.

Each environment has its own `~/.claude`: sessions the desktop app runs in WSL read the WSL one, so
install the marketplace and plugins there (or at project scope), not only on Windows.

### Recommended official plugins

Two plugins from Anthropic's official marketplace `claude-plugins-official` (available without
adding it) help the agent write and test new skills, agents and plugins well:

```bash
claude plugin install skill-creator@claude-plugins-official --scope user
claude plugin install plugin-dev@claude-plugins-official --scope user
```

## Plugins

### `git` - workflow skills

The agent uses these on its own when the task calls for them; each can also be run by hand. They
read the repository's own conventions (branch names, commit messages, test commands) instead of
assuming any, and use the GitLab or GitHub connector when the session has one, otherwise `glab` or
`gh`.

| Skill | Command | What it does |
|---|---|---|
| `commit` | `/git:commit [instructions]` | Run the relevant tests, fix failures, split the changes into sensible commits that follow the repository's convention, on a task branch |
| `mr` | `/git:mr [instructions]` | Push, open or update the GitLab merge request or GitHub pull request, drive CI to green |
| `mr-feedback` | `/git:mr-feedback [instructions]` | Apply review comments in new commits and reply in each discussion |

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
into `main` through a merge request; the pipeline runs the tests above.

## License

[MIT](LICENSE)
