# claude-plugins

Claude Code plugin marketplace `mk-tools`. See README.md for what each plugin does.

## What belongs here

Only skills, hooks and agents that are useful in most repositories. Something specific to one
project (how to start its database, its test commands, its conventions) goes into that project's
`.claude/` or CLAUDE.md instead; a one-time setup guide goes nowhere. Skills read the repository's
conventions at run time rather than hardcoding a project's names, tools or formats.

## Layout

- `.claude-plugin/marketplace.json` lists every plugin in `plugins/`.
- `plugins/<name>/.claude-plugin/plugin.json` is the manifest; skills live in
  `plugins/<name>/skills/<skill>/SKILL.md`, agents in `plugins/<name>/agents/<agent>.md`, hooks in
  `plugins/<name>/hooks/hooks.json`, scripts that skills, agents or hooks run in
  `plugins/<name>/scripts/`.
- Scripts are Python 3.8+ (standard library only) and must run on Linux: the plugins are used from
  sessions in Linux and WSL. Skills and agents refer to them through `${CLAUDE_PLUGIN_ROOT}`.
- `tests/` holds the layout checks and unittest tests for the scripts.

## Conventions

- Skills, hooks and docs are written in English.
- Skills the agent should use on its own have a description that says when to use them and no
  `disable-model-invocation`.
- No `version` in plugin manifests: every commit on `main` is a release.
- Keep every text file LF (`.gitattributes` enforces it); `.sh` files break with CRLF.
- Commit subjects: `<plugin or area>: <summary>`, imperative mood.
- Branches: `main` plus short-lived feature branches, merged through merge requests.

## Tests

```bash
python -m unittest discover -s tests
```
