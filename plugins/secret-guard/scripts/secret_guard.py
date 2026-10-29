#!/usr/bin/env python3
"""PreToolUse hook: blocks `git commit` / `git push` run by the agent when the changes contain secrets.

Reads the hook input JSON from stdin. Exits 0 to let the command run, or 2 with the findings on
stderr to block it. A line can be allowed explicitly with a `secret-guard:allow` comment.
"""
import json
import re
import shlex
import subprocess
import sys

ALLOW_MARKER = "secret-guard:allow"
MAX_FILE_BYTES = 1_000_000
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

RULES = [
    ("private key", re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("GitLab token", re.compile(r"\bgl(?:pat|dt|rt|ptt)-[A-Za-z0-9_-]{20,}")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("credentials in URL", re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@${}]+:[^/\s:@${}]+@", re.IGNORECASE)),
]
SECRET_KEY = r"(?i)\b\w*?(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)\b[\"']?\s*[:=]\s*"
# In code only a quoted literal counts (`password = "x"`), so `password = request.getPassword()` passes.
QUOTED_SECRET = re.compile(SECRET_KEY + r"[\"'](?![$%{<*])[^\"'\s]{3,}[\"']")
# In config files a bare value counts too (`password: 2137`), but placeholders such as `${DB_PASSWORD}` don't.
BARE_SECRET = re.compile(SECRET_KEY + r"(?![$%{<*\"'])[^\s\"',;#]{3,}")
CONFIG_FILES = re.compile(r"(?:\.(?:ya?ml|properties|env|conf|cfg|ini|toml|json|xml)|(?:^|/)\.env(?:\.[\w.-]+)?)$")
SECRET_FILE_NAMES = re.compile(r"(?:^|/)(?:\.env(?:\.[\w.-]+)?|id_(?:rsa|ecdsa|ed25519)|[^/]+\.(?:pem|p12|pfx|keystore|jks))$")
SAFE_ENV_FILES = re.compile(r"\.env\.(?:example|sample|template)$")


def git(cwd, *args):
    result = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, errors="replace")
    return result.stdout if result.returncode == 0 else None


def git_actions(command):
    """Returns (directory, action) for each `git commit` / `git push` in the command."""
    actions = []
    directory = None
    for segment in re.split(r"&&|\|\||;|\|", command):
        try:
            words = shlex.split(segment)
        except ValueError:
            words = segment.split()
        while words and re.match(r"^\w+=", words[0]):
            words = words[1:]
        if not words:
            continue
        if words[0] == "cd" and len(words) > 1:
            directory = words[1]
            continue
        if words[0] != "git":
            continue
        target = directory
        offset = 1
        while offset < len(words) and words[offset].startswith("-"):
            if words[offset] == "-C" and offset + 1 < len(words):
                target = words[offset + 1]
                offset += 2
            elif words[offset] == "-c":
                offset += 2
            else:
                offset += 1
        if offset < len(words) and words[offset] in ("commit", "push"):
            actions.append((target, words[offset]))
    return actions


def added_lines_from_diff(diff):
    """Yields (file, line_number, text) for every added line of a unified diff."""
    current_file = None
    line_number = 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current_file = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            line_number = int(match.group(1)) - 1 if match else 0
        elif current_file is None:
            continue
        elif line.startswith("+"):
            line_number += 1
            yield current_file, line_number, line[1:]
        elif not line.startswith("-"):
            line_number += 1


def pending_changes(cwd):
    """Everything a commit might include: staged, unstaged tracked and untracked files."""
    diff = (git(cwd, "diff", "--cached", "-U0", "--no-color") or "") + (git(cwd, "diff", "-U0", "--no-color") or "")
    lines = list(added_lines_from_diff(diff))
    files = {file for file, _, _ in lines}
    untracked = (git(cwd, "ls-files", "--others", "--exclude-standard") or "").splitlines()
    root = (git(cwd, "rev-parse", "--show-toplevel") or cwd).strip()
    for file in untracked:
        files.add(file)
        try:
            with open(f"{root}/{file}", "rb") as handle:
                content = handle.read(MAX_FILE_BYTES + 1)
        except OSError:
            continue
        if len(content) > MAX_FILE_BYTES or b"\0" in content:
            continue
        for number, text in enumerate(content.decode("utf-8", "replace").splitlines(), start=1):
            lines.append((file, number, text))
    return files, lines


def unpushed_changes(cwd):
    """Changes in commits that a push would send."""
    for base_ref in ("@{upstream}", "origin/HEAD"):
        base = git(cwd, "merge-base", base_ref, "HEAD")
        if base:
            break
    else:
        base = EMPTY_TREE
    diff = git(cwd, "diff", base.strip(), "HEAD", "-U0", "--no-color") or ""
    lines = list(added_lines_from_diff(diff))
    return {file for file, _, _ in lines}, lines


def mask(text):
    text = text.strip()
    return text if len(text) <= 12 else f"{text[:6]}…{text[-3:]}"


def scan(files, lines):
    findings = []
    for file in sorted(files):
        if SECRET_FILE_NAMES.search(file) and not SAFE_ENV_FILES.search(file):
            findings.append(f"{file}: file that usually holds secrets")
    for file, number, text in lines:
        if ALLOW_MARKER in text:
            continue
        rules = RULES + [("hardcoded password or secret", BARE_SECRET if CONFIG_FILES.search(file) else QUOTED_SECRET)]
        for rule_name, pattern in rules:
            match = pattern.search(text)
            if match:
                findings.append(f"{file}:{number}: {rule_name} ({mask(match.group(0))})")
                break
    return findings


def main():
    try:
        hook_input = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    command = hook_input.get("tool_input", {}).get("command", "")
    session_cwd = hook_input.get("cwd") or "."
    findings = []
    for directory, action in git_actions(command):
        cwd = session_cwd if directory is None else (directory if directory.startswith("/") else f"{session_cwd}/{directory}")
        if git(cwd, "rev-parse", "--git-dir") is None:
            continue
        files, lines = pending_changes(cwd) if action == "commit" else unpushed_changes(cwd)
        findings.extend(f"[{action}] {finding}" for finding in scan(files, lines))
    if not findings:
        return 0
    print("secret-guard blocked this command: possible secrets in the changes.", file=sys.stderr)
    for finding in dict.fromkeys(findings):
        print(f"  - {finding}", file=sys.stderr)
    print(
        "Move the value to an environment variable or an ignored local file, or, if it is not a secret, "
        f"add a `{ALLOW_MARKER}` comment on that line. Tell the user what was found.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
