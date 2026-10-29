# claude-plugins

Personal [Claude Code](https://code.claude.com) plugin marketplace `mk-tools`.

## Usage

```bash
claude plugin marketplace add git@gitlab.com:m4teusz-korzeniowski/claude-plugins.git
claude plugin install <plugin>@mk-tools
```

## Plugins

| Plugin | Command | Description |
|---|---|---|
| `new-task` | `/new-task:new-task [branch-name]` | Check the working tree, update the default branch and create a task branch from it |
| `commit` | `/commit:commit [extra instructions]` | Run the relevant tests and split the changes into sensible commits |
| `secret-guard` | hook, runs on its own | Block `git commit` / `git push` run by the agent when the changes contain secrets |

## License

[MIT](LICENSE)
