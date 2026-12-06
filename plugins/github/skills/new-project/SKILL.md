---
name: new-project
description: Weigh the user's idea for a new project and how they picture it, recommend how to lay it out on GitHub - one repository, several, several in an organization, or a part of an existing repository - and talk it through; once the user decides, create the repositories, each with a README that records what it holds and why. Use when the user describes a new project or idea, asks whether their plan for it makes sense, whether it should be one repository or several, whether it needs an organization, or asks to create the repositories for it. Also available as /github:new-project [idea].
argument-hint: "[idea]"
---

Help the user decide how a new project is laid out on GitHub, then create exactly that, through
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/projects.py`. Talk to the user in their language.

The idea from the user (may be empty; then it is in the conversation, or ask for it): $ARGUMENTS

The conversation is the main part. Nothing is created until the user has decided and approved the
plan; after that only the repositories and their READMEs are created. Choosing the stack, setting
up code, CI, `.gitignore` or a license belongs to work in the new repositories, not to this skill.

## Rules

- One repository unless a concrete reason splits it, and the personal account unless a concrete
  reason calls for an organization. "It might grow" is not a reason.
- Every repository is private unless the user says it is public.
- A repository with commits is never changed, renamed or deleted. A taken name means another name
  or the user's decision.
- Organizations can't be created through the GitHub API, with any token: the user creates one on
  github.com and the skill checks it afterwards.

## 1. The idea and the facts

Read the idea: what the user wants to achieve and how they picture it. Run
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/projects.py inspect` (read-only): the account, its plan and
the organizations the user can create repositories in. When `gh` is not logged in or the token
lacks `read:org`, stop and say what `gh auth status` shows (`gh auth refresh -s read:org` adds the
scope).

List the user's repositories and those of their organizations
(`gh repo list <owner> --limit 200 --json name,description,isArchived`): one may already cover the
idea, or the idea may be a feature of it.

When the decision depends on something the idea leaves open, ask, a few questions at once:

- what the parts are (an app, an API, a library, a CLI, infrastructure, docs) and whether they
  change together;
- whether a part is released or published on its own (a package registry, an app store, a
  separate version);
- who works on it besides the user and who may see which part;
- what is public and what stays private.

## 2. Assessment and recommendation

Confront the user's picture with the criteria below. Say plainly what holds up and what doesn't,
and why: a split without a reason, an organization nothing calls for, a part that belongs in an
existing repository, or the opposite, something they keep together that has to be apart. Then
recommend one layout, in a few sentences, and in one line each the options left out and why.

**One repository** is the default: the parts change together, are released together and are worked
on by the same people. A monorepo with a directory per part (`app/`, `api/`, `docs/`) is still one
repository.

**Several repositories** only for one of these:

- a part has its own release cycle or version, such as a library published to a package registry
  and used by others;
- parts need different visibility (a public SDK or docs, a private backend);
- different people may access different parts;
- a part is meant to be reused by other projects;
- the toolchains or CI differ so much that one repository would fight them.

**An organization** only when there are several repositories that belong together and one of:

- other people work on them, now or soon, and need access through teams rather than per
  repository;
- the project has its own name or brand, or may be handed over or sold;
- the user wants it kept apart from their personal account.

Several repositories alone don't need an organization, and an organization the user already has
fits when the project belongs to it. Mention when a repository would be private on a Free plan
(`plan` from `inspect`): it gets no rulesets, so its branches can't be protected later.

Stop here and discuss. The user may disagree, add facts or change the idea; weigh it again and
update the recommendation. Move on only when the user has decided on a layout.

## 3. Plan

Names are short, lowercase and hyphenated. Check the owner and the names with
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/projects.py inspect --owner <owner> --name <name> [--name ...]`.
A `free` owner name can still become an organization; `redirect` means a moved or renamed
repository answers under that name and reusing it ends that redirect.

Write the plan into a temporary directory:

```bash
plan_dir=$(mktemp -d)
```

One README per repository (`$plan_dir/<name>.md`), in the language the user wants for the project,
short, without empty sections:

- the project's name and what it is, for whom, from the idea;
- what this repository holds and what it doesn't; for a monorepo, the planned directories;
- with several repositories, the others with their links (`https://github.com/<owner>/<name>`);
- the decisions from the conversation and their reasons (why one repository or why this split,
  why an organization), and the questions left open, if any.

And `$plan_dir/plan.json`:

```json
{"owner": "<account or organization>",
 "repositories": [{"name": "api", "description": "One sentence", "visibility": "private",
                   "topics": ["optional", "lowercase"], "readme": "api.md"}]}
```

Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/projects.py plan --file "$plan_dir/plan.json"`
(read-only). It validates the plan and says per repository whether it will be created, gets only
its README (it exists and is empty) or stays as it is (it has commits).

Show the user the owner (and whether it is an organization to create), per repository its name,
visibility, description and README, and every entry of `warnings`. Wait for approval. When the
user changes something, edit the files and run `plan` again.

## 4. Organization

Only when the owner is a new organization: give the user
`https://github.com/account/organizations/new?plan=free` and the exact name, and wait until they
say it is done. Then run `inspect --owner <name>` again: `type` must be `Organization` and the
organization must be in `organizations` with `can_create_repositories`. Then `plan` again.

## 5. Create

`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/projects.py apply --file "$plan_dir/plan.json"`, then
`rm -rf "$plan_dir"`. It creates the missing repositories and commits each README as the first
commit (`Add README`, signed by GitHub). When it fails part way, report GitHub's message and keep
the plan directory; after the fix, running it again adds what is missing and skips the rest.

## 6. Report

List each repository's URL and the organization when one was created. The next steps happen in
the repositories themselves, so only mention them: clone a repository and work out its stack and
setup in a session there, and protect its branches with `/github:protect-branches` once it has the
code and CI worth protecting.
