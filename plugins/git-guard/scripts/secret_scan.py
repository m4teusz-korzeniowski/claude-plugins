"""Finds secrets in the changes a `git commit` or `git push` would send.

Used by git_guard.py. A line can be allowed explicitly with a `secret-guard:allow` comment.
"""
import os
import re

from gitutil import git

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
    """Everything a commit might include: staged, unstaged tracked and untracked files.

    The hook runs before the command, so a `git add x && git commit` has not staged anything yet.
    """
    diff = (git(cwd, "diff", "--cached", "-U0", "--no-color") or "") + (git(cwd, "diff", "-U0", "--no-color") or "")
    lines = list(added_lines_from_diff(diff))
    files = {file for file, _, _ in lines}
    untracked = (git(cwd, "ls-files", "--others", "--exclude-standard") or "").splitlines()
    root = (git(cwd, "rev-parse", "--show-toplevel") or cwd).strip()
    for file in untracked:
        files.add(file)
        try:
            with open(os.path.join(root, file), "rb") as handle:
                content = handle.read(MAX_FILE_BYTES + 1)
        except OSError:
            continue
        if len(content) > MAX_FILE_BYTES or b"\0" in content:
            continue
        for number, text in enumerate(content.decode("utf-8", "replace").splitlines(), start=1):
            lines.append((file, number, text))
    return files, lines


def unpushed_changes(cwd):
    """Changes in commits that a push of the current branch would send."""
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


def scan_commit(cwd):
    return scan(*pending_changes(cwd))


def scan_push(cwd):
    return scan(*unpushed_changes(cwd))
