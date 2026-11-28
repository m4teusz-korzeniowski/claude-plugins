#!/usr/bin/env python3
"""Check, before anything is pushed, that a GitLab to GitHub migration can keep its guarantees.

Covers checklist items P1-P4 and P6: tools and logins (GitLab read-only, no GitHub delete scope), SSH to
GitHub without prompts, the target owner, that every key which signed the user's commits is a
signing key on GitHub and every committer email is verified there, and that no file in the history
is too large for GitHub. Read-only: GET requests, `ssh -T`,
`git ls-remote`, `git rev-list`, `git cat-file`, `git config --get`.

Which key signed a commit is read from the signature itself (SSH signatures embed the public key),
so the result does not depend on the local verification setup.

Exit code: 0 when everything passes (warnings allowed), 1 when something must be fixed first,
2 when the check could not run.
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_repo  # noqa: E402

GH_SCOPES = ("repo", "workflow", "read:org", "user", "admin:public_key", "admin:ssh_signing_key")
GH_FORBIDDEN_SCOPES = ("delete_repo",)
GITLAB_READ_ONLY_SCOPES = {"read_api", "read_repository", "read_user", "read_registry"}
MAX_BLOB_BYTES = 100 * 1024 * 1024  # GitHub rejects larger files
WARN_BLOB_BYTES = 50 * 1024 * 1024  # GitHub warns above this
SETUP_GUIDE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "skills", "migrate", "references", "setup.md")


def call(args, cwd=None, timeout=60):
    """(exit code, stdout, stderr); exit code 127 when the program is missing."""
    if shutil.which(args[0]) is None:
        return 127, "", "{} not found".format(args[0])
    try:
        result = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", "timed out after {}s".format(timeout)
    return result.returncode, result.stdout.decode("utf-8", "replace"), result.stderr.decode("utf-8", "replace")


def signature_block(raw):
    """The signature from a raw commit's `gpgsig` header, or None."""
    header = raw.split(b"\n\n", 1)[0].split(b"\n")
    for index, line in enumerate(header):
        if line.startswith((b"gpgsig ", b"gpgsig-sha256 ")):
            lines = [line.split(b" ", 1)[1]]
            for follow in header[index + 1:]:
                if not follow.startswith(b" "):
                    break
                lines.append(follow[1:])
            return b"\n".join(lines).decode("ascii", "replace")
    return None


def read_string(data, offset):
    length = int.from_bytes(data[offset:offset + 4], "big")
    return data[offset + 4:offset + 4 + length], offset + 4 + length


def fingerprint(key_blob):
    """OpenSSH SHA256 fingerprint of a public key blob."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(key_blob).digest()).decode().rstrip("=")


def ssh_signature_fingerprint(signature):
    """Fingerprint of the public key embedded in an SSH signature, or None for other formats."""
    if "BEGIN SSH SIGNATURE" not in signature:
        return None
    body = "".join(line for line in signature.splitlines() if line and not line.startswith("-----"))
    data = base64.b64decode(body)
    if not data.startswith(b"SSHSIG"):
        return None
    key_blob, _ = read_string(data, 6 + 4)
    return fingerprint(key_blob)


def public_key_fingerprint(line):
    """Fingerprint of an OpenSSH public key line (`ssh-ed25519 AAAA... comment`)."""
    parts = line.split()
    return fingerprint(base64.b64decode(parts[1])) if len(parts) >= 2 else None


def parse_scopes(headers):
    """Scopes from the `X-Oauth-Scopes` response header of `gh api -i`."""
    for line in headers.splitlines():
        name, _, value = line.partition(":")
        if name.strip().lower() == "x-oauth-scopes":
            return {scope.strip() for scope in value.split(",") if scope.strip()}
    return None


class Report:
    def __init__(self):
        self.items = []

    def add(self, item, status, message, fix=None):
        self.items.append({"item": item, "status": status, "message": message, "fix": fix})

    @property
    def failed(self):
        return any(entry["status"] == "fail" for entry in self.items)

    def render(self):
        lines = []
        for entry in self.items:
            lines.append("[{}] {} {}".format(entry["status"].upper(), entry["item"], entry["message"]))
        fixes = [entry for entry in self.items if entry["fix"] and entry["status"] != "ok"]
        if fixes:
            lines += ["", "To do before the migration (details: {}):".format(SETUP_GUIDE)]
            lines += ["- {}: {}".format(entry["item"], entry["fix"]) for entry in fixes]
        lines += ["", "Result: " + ("FAIL" if self.failed else "PASS")]
        return "\n".join(lines)


def check_tools(report):
    for tool in ("git", "gh", "glab", "ssh", "ssh-keygen"):
        code, out, _ = call([tool, "--version"] if tool not in ("ssh", "ssh-keygen") else [tool, "-V"])
        if code == 127:
            report.add("P1", "fail", "{} is not installed".format(tool),
                       "install {} (setup guide: tools)".format(tool))


def check_github(report, owner):
    code, out, err = call(["gh", "api", "-i", "user"])
    if code != 0:
        report.add("P1", "fail", "gh is not logged in to github.com",
                   "gh auth login -h github.com -p ssh -s " + ",".join(GH_SCOPES[1:]))
        return None
    headers, _, body = out.partition("\r\n\r\n") if "\r\n\r\n" in out else out.partition("\n\n")
    login = json.loads(body)["login"]
    scopes = parse_scopes(headers)
    if scopes is None:
        report.add("P1", "warn", "gh token scopes unknown (fine-grained token?)", None)
    else:
        missing = [scope for scope in GH_SCOPES if scope not in scopes]
        forbidden = [scope for scope in GH_FORBIDDEN_SCOPES if scope in scopes]
        if missing:
            report.add("P1", "fail", "gh is missing scopes: " + ", ".join(missing),
                       "gh auth refresh -h github.com -s " + ",".join(missing))
        if forbidden:
            report.add("P1", "fail", "gh token can delete repositories ({})".format(", ".join(forbidden)),
                       "gh auth refresh -h github.com -r " + ",".join(forbidden))
        if not missing and not forbidden:
            report.add("P1", "ok", "gh logged in as {} with the needed scopes, no delete scope".format(login))

    if owner and owner.lower() != login.lower():
        code, out, _ = call(["gh", "api", "user/memberships/orgs/" + owner])
        membership = json.loads(out) if code == 0 else {}
        if membership.get("role") == "admin" and membership.get("state") == "active":
            report.add("P2", "ok", "{} is an organization you administer".format(owner))
        else:
            report.add("P2", "fail", "{} is not an organization you administer".format(owner),
                       "create it at https://github.com/organizations/new or ask for the admin role")
    elif owner:
        report.add("P2", "ok", "target is your personal account {}".format(login))
    return login


def check_gitlab(report, host):
    code, out, err = call(["glab", "api", "--hostname", host, "user"])
    if code != 0:
        report.add("P1", "fail", "glab is not logged in to {}".format(host),
                   "create a read-only token (setup guide: GitLab token) and run: glab auth login --hostname {} --stdin < <token file>".format(host))
        return
    code, out, _ = call(["glab", "api", "--hostname", host, "personal_access_tokens/self"])
    scopes = set(json.loads(out).get("scopes", [])) if code == 0 else None
    if scopes is None:
        report.add("P1", "fail", "glab does not use a personal access token, so it cannot be confirmed read-only",
                   "log in with a read-only token (setup guide: GitLab token)")
    elif scopes - GITLAB_READ_ONLY_SCOPES:
        report.add("P1", "fail", "glab token can write: " + ", ".join(sorted(scopes - GITLAB_READ_ONLY_SCOPES)),
                   "replace it with a token limited to read_api, read_repository (setup guide: GitLab token)")
    else:
        report.add("P1", "ok", "glab uses a read-only token ({})".format(", ".join(sorted(scopes))))


def check_ssh(report):
    code, out, err = call(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-T", "git@github.com"])
    text = out + err
    if "successfully authenticated" in text:
        report.add("P3", "ok", text.strip().splitlines()[-1])
    elif "Host key verification failed" in text:
        report.add("P3", "fail", "github.com is not in known_hosts, so ssh can't connect without a prompt",
                   "add GitHub's published host keys to ~/.ssh/known_hosts (setup guide: SSH key)")
    else:
        report.add("P3", "fail", "ssh to github.com fails without a prompt: " + (text.strip().splitlines() or ["?"])[-1],
                   "add the key on GitHub and a Host github.com entry (setup guide: SSH key)")


def source_heads(repo, host):
    """Branch and tag objects the clone's GitLab remote has, checked to be present locally."""
    code, out, err = call(["git", "remote", "-v"], cwd=repo)
    remote = next((line.split()[0] for line in out.splitlines() if host in line), None)
    if remote is None:
        raise compare_repo.CompareError("{} has no remote on {}".format(repo, host))
    refs, _ = compare_repo.parse_ls_remote(compare_repo.run(["git", "ls-remote", "--symref", remote], cwd=repo))
    heads = sorted({sha for name, sha in refs.items() if not name.endswith("^{}")})
    if heads:
        present = compare_repo.run(["git", "cat-file", "--batch-check"], cwd=repo,
                                   stdin="".join(sha + "\n" for sha in heads).encode()).decode()
        if " missing" in present:
            raise compare_repo.CompareError("{} lacks objects of its {} remote, fetch it first".format(repo, host))
    return heads


def large_blobs(batch_check):
    """(size, path) of blobs over the warning limit from `git cat-file --batch-check` output."""
    found = []
    for line in batch_check.splitlines():
        fields = line.split(" ", 3)
        if len(fields) >= 3 and fields[0] == "blob" and int(fields[2]) > WARN_BLOB_BYTES:
            found.append((int(fields[2]), fields[3] if len(fields) > 3 else ""))
    return sorted(found, reverse=True)


def check_sizes(report, repos, host):
    for repo in repos:
        name = os.path.basename(repo.rstrip("/"))
        try:
            heads = source_heads(repo, host)
            if not heads:
                report.add("P6", "ok", "{}: empty repository".format(name))
                continue
            objects = compare_repo.run(["git", "rev-list", "--objects"] + heads, cwd=repo)
            sizes = compare_repo.run(["git", "cat-file", "--batch-check=%(objecttype) %(objectname) %(objectsize) %(rest)"],
                                     cwd=repo, stdin=objects.encode()).decode()
        except compare_repo.CompareError as error:
            report.add("P6", "fail", str(error), "fetch the GitLab remote in that clone")
            continue
        blobs = large_blobs(sizes)
        over = [blob for blob in blobs if blob[0] > MAX_BLOB_BYTES]
        listed = ", ".join("{} ({} MB)".format(path, size // (1024 * 1024)) for size, path in blobs[:5])
        if over:
            report.add("P6", "fail", "{}: files over 100 MB in history, GitHub rejects the push: {}".format(name, listed),
                       "decide with the user: Git LFS or rewriting history (both change the repository)")
        elif blobs:
            report.add("P6", "warn", "{}: files over 50 MB in history: {}".format(name, listed))
        else:
            report.add("P6", "ok", "{}: no file over 50 MB in history".format(name))


def user_signatures(repos, emails, host):
    """(SSH key fingerprints, GPG-signed commit count, committer emails) of the user's signed commits."""
    keys, gpg, committers = {}, 0, set()
    for repo in repos:
        heads = source_heads(repo, host)
        if not heads:
            continue
        shas = compare_repo.run(["git", "rev-list"] + heads, cwd=repo).split()
        raw = compare_repo.parse_batch(compare_repo.run(["git", "cat-file", "--batch"], cwd=repo,
                                                        stdin="".join(sha + "\n" for sha in shas).encode()))
        for sha, commit in raw.items():
            signed, email = compare_repo.commit_info(commit)
            if not signed or email not in emails:
                continue
            committers.add(email)
            key = ssh_signature_fingerprint(signature_block(commit))
            if key:
                keys.setdefault(key, os.path.basename(repo.rstrip("/")))
            else:
                gpg += 1
    return keys, gpg, committers


def check_signing(report, repos, emails, host, login, extra_keys=()):
    if login is None:
        report.add("P4", "fail", "cannot check signing keys without gh", "log in with gh first")
        return
    try:
        keys, gpg, committers = user_signatures(repos, emails, host)
    except compare_repo.CompareError as error:
        report.add("P4", "fail", str(error), "fetch the GitLab remote in that clone, or pass the right --repo")
        return
    code, out, _ = call(["gh", "api", "--paginate", "user/ssh_signing_keys"])
    on_github = {public_key_fingerprint(entry["key"]) for entry in json.loads(out or "[]")} if code == 0 else set()
    code, out, _ = call(["git", "config", "--get", "user.signingkey"], cwd=repos[0] if repos else None)
    current = out.strip()
    if current:
        path = os.path.expanduser(current[len("key::"):] if current.startswith("key::") else current)
        line = open(path + ("" if path.endswith(".pub") else ".pub")).read() if os.path.exists(path) else current
        try:
            keys.setdefault(public_key_fingerprint(line), "user.signingkey (new commits)")
        except (ValueError, IndexError):
            pass
    for path in extra_keys:
        path = os.path.expanduser(path)
        with open(path + ("" if path.endswith(".pub") else ".pub")) as handle:
            keys.setdefault(public_key_fingerprint(handle.read()), os.path.basename(path))
    for key, where in sorted(keys.items()):
        if key in on_github:
            report.add("P4", "ok", "signing key {} ({}) is on GitHub".format(key, where))
        else:
            report.add("P4", "fail", "signing key {} ({}) is not a GitHub signing key".format(key, where),
                       "gh ssh-key add <its .pub file> --type signing --title <name> (setup guide: signing keys)")
    if gpg:
        report.add("P4", "warn", "{} of your commits are GPG-signed; compare their keys with `gh api user/gpg_keys`".format(gpg))

    code, out, _ = call(["gh", "api", "--paginate", "user/emails"])
    verified = {entry["email"].lower() for entry in json.loads(out or "[]") if entry.get("verified")} if code == 0 else set()
    for email in sorted(committers | set(emails)):
        if email in verified:
            report.add("P4", "ok", "email {} is verified on GitHub".format(email))
        else:
            report.add("P4", "fail", "email {} is not a verified email on GitHub".format(email),
                       "add and verify it at https://github.com/settings/emails")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--owner", help="GitHub organization or user the repositories move to")
    parser.add_argument("--repo", action="append", default=[], help="local clone of a source project (repeatable)")
    parser.add_argument("--email", action="append", default=[],
                        help="the user's committer email (repeatable; default: git config user.email)")
    parser.add_argument("--signing-key", action="append", default=[],
                        help="another key that will sign commits for GitHub remotes (repeatable)")
    parser.add_argument("--gitlab-host", default="gitlab.com")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        return run_checks(args)
    except Exception as error:  # report, don't crash, so the agent sees what broke
        print("ERROR: preflight could not run: {}: {}".format(type(error).__name__, error), file=sys.stderr)
        return 2


def run_checks(args):
    report = Report()
    check_tools(report)
    if report.failed:
        print(report.render())
        return 1
    emails = {email.lower() for email in args.email}
    if not emails:
        code, out, _ = call(["git", "config", "--get", "user.email"])
        emails = {out.strip().lower()} if out.strip() else set()
    login = check_github(report, args.owner)
    check_gitlab(report, args.gitlab_host)
    check_ssh(report)
    repos = [os.path.abspath(repo) for repo in args.repo]
    check_signing(report, repos, emails, args.gitlab_host, login, args.signing_key)
    check_sizes(report, repos, args.gitlab_host)
    print(json.dumps(report.items, indent=2) if args.json else report.render())
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
