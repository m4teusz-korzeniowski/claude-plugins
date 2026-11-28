# Preparing a machine for the migration

What `preflight.py` asks for, step by step. This is done once per machine, in its own session and
not in the migration session: some steps need the user in a browser, and the migration should only
start once preflight passes. Paths and names below are examples; keep the user's own where they
exist.

## Prompt for the setup session

When preflight fails, the `migrate` skill shows its output and this prompt, filled in, for the user
to paste into a new session:

> Help me prepare this machine for moving repositories from GitLab to GitHub. Preflight reported:
> `<the FAIL and WARN lines>`. Follow `<absolute path of this file>`. Do every step that doesn't
> need me, show each change to files under `~/.ssh` or to git config before making it, and tell me
> exactly what I have to do myself (browser logins, creating the GitLab token, verifying an email).
> Don't change anything on GitLab. When done, run
> `python3 <absolute path of preflight.py> --owner <owner> --repo <clone> ...` and show the result.

## Tools

`git`, `ssh`, `gh` and `glab` must be on the `PATH` of the sessions. Without sudo, install the
official release binaries into `~/.local/bin` and check them against the published checksums:
`gh_<version>_linux_amd64.tar.gz` with `gh_<version>_checksums.txt` from
`github.com/cli/cli/releases`, and `glab_<version>_linux_amd64.tar.gz` with `checksums.txt` from
`gitlab.com/gitlab-org/cli/-/releases`. With sudo, the official apt repositories keep them updated.

## GitHub login

The user runs this, since it opens a browser:

```bash
gh auth login -h github.com -p ssh -s workflow,read:org,user,admin:public_key,admin:ssh_signing_key
```

`repo` comes by default. Don't add `delete_repo`: without it, nothing in the migration can delete a
GitHub repository. Remove it if present: `gh auth refresh -h github.com -r delete_repo`.

## GitLab token

`glab` logs in with a personal access token that can only read, so the migration cannot change
GitLab whatever it runs. The user creates it at `https://gitlab.com/-/user_settings/personal_access_tokens`:
scopes `read_api` and `read_repository` only, an expiry date a few weeks out. Then:

```bash
glab auth login --hostname gitlab.com --stdin < <file with the token>
```

and deletes the file. A browser (OAuth) login gets the `api` scope, which can write: preflight
rejects it. Git itself keeps using SSH for GitLab, unchanged.

## SSH key for GitHub

Using a separate key for GitHub keeps the platforms independent: either key can be revoked without
touching the other. A key without a passphrase is the user's choice; preflight does not object.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_github -C "<email> github"
gh ssh-key add ~/.ssh/id_ed25519_github.pub --type authentication --title "<host> auth"
gh ssh-key add ~/.ssh/id_ed25519_github.pub --type signing --title "<host> signing"
```

Tell ssh to use it for GitHub, in `~/.ssh/config`:

```
Host github.com
    HostName github.com
    User git
    IdentityFile ~/.ssh/id_ed25519_github
    IdentitiesOnly yes
```

Add GitHub's host keys from its API, so the first connection doesn't stop at a prompt (the API is
reached over HTTPS, which authenticates them):

```bash
curl -fsSL https://api.github.com/meta | python3 -c 'import json,sys; print("\n".join("github.com " + k for k in json.load(sys.stdin)["ssh_keys"]))' >> ~/.ssh/known_hosts
```

Check: `ssh -o BatchMode=yes -T git@github.com` greets the user by name.

## Signing keys

GitHub shows a commit as Verified only if the key that signed it is a **signing** key on the
account. The migrated history is signed with the key used so far, so that key goes on GitHub as a
signing key too, and as a signing key only: it gives no access to the account.

```bash
gh ssh-key add <key used so far>.pub --type signing --title "<host> signing (history)"
```

So that commits for GitHub repositories are signed with the new key while GitLab repositories keep
the old one, choose the key by remote, in `~/.gitconfig`:

```
[includeIf "hasconfig:remote.*.url:git@github.com:**"]
    path = ~/.gitconfig-github
```

and in `~/.gitconfig-github`:

```
[user]
    signingkey = ~/.ssh/id_ed25519_github.pub
```

Add the new key to the allowed signers file (`git config --get gpg.ssh.allowedSignersFile`), so
local verification knows it: `<email> namespaces="git" <contents of id_ed25519_github.pub>`.

Check, in a clone with a GitHub remote: `git config --get user.signingkey` names the new key. Pass
it to preflight with `--signing-key ~/.ssh/id_ed25519_github`.

For GPG signing instead of SSH, the same applies with `gh gpg-key add` and `gpg.format`.

## Emails

Every committer email of the user's signed commits must be added and **verified** on GitHub
(`https://github.com/settings/emails`); unverified, the commits show as Unverified. The user does
this in the browser.
