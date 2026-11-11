# claude-plugins

Claude Code plugin marketplace `mk-tools`. See README.md for what each plugin does.

## Layout

- `.claude-plugin/marketplace.json` lists every plugin in `plugins/`.
- `plugins/<name>/.claude-plugin/plugin.json` is the manifest; skills live in
  `plugins/<name>/skills/<skill>/SKILL.md`, hooks in `plugins/<name>/hooks/hooks.json`.
- Hook scripts are Python 3.8+ (standard library only) started through `scripts/run.sh`, because
  they must run on Linux, WSL and Windows (Git Bash).
- `tests/` holds unittest tests for the hook scripts and the layout checks.

## Conventions

- Skills, hooks and docs are written in English (`dev-env/ssh-signing` is the exception, kept in
  Polish).
- Skills the agent should use on its own have a description that says when to use them and no
  `disable-model-invocation`. Keep `disable-model-invocation: true` for skills that change the
  user's system setup.
- No `version` in plugin manifests: every commit on `main` is a release.
- Keep every text file LF (`.gitattributes` enforces it); `.sh` files break with CRLF.
- Commit subjects: `<plugin or area>: <summary>`, imperative mood.
- Branches: `main` plus short-lived feature branches, merged through merge requests.

## Tests

```bash
python -m unittest discover -s tests
```
