"""Small git helpers shared by the git-guard scripts."""
import fnmatch
import os
import re
import subprocess

DEFAULT_PROTECTED_BRANCHES = ("main", "master", "develop", "release/*")
# Agent session branches: `claude/<name>` or a name ending with a random suffix such as `-9579ae`.
GENERATED_BRANCH = re.compile(r"^claude/|-[0-9a-f]{6}$")


def git(cwd, *args):
    """Runs git in cwd. Returns stdout, or None when git fails or cannot run there."""
    try:
        result = subprocess.run(
            ["git", "-C", cwd, *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
    except (OSError, ValueError):
        return None
    return result.stdout if result.returncode == 0 else None


def resolve_path(base, path):
    """Resolves a `cd` or `git -C` argument against base, the way the shell would."""
    path = os.path.expanduser(path)
    if os.name == "nt":
        # Git Bash paths such as /c/Users/me mean C:/Users/me to a Windows Python.
        match = re.match(r"^/([a-zA-Z])(/.*)?$", path)
        if match:
            path = f"{match.group(1).upper()}:{match.group(2) or '/'}"
    return path if os.path.isabs(path) else os.path.normpath(os.path.join(base, path))


def is_repository(cwd):
    return git(cwd, "rev-parse", "--git-dir") is not None


def current_branch(cwd):
    return (git(cwd, "branch", "--show-current") or "").strip()


def upstream_branch(cwd):
    """The branch name (without the remote) that the current branch tracks, or ""."""
    upstream = (git(cwd, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}") or "").strip()
    return upstream.split("/", 1)[1] if "/" in upstream else ""


def base_branch(cwd):
    """The branch new work starts from: develop when origin has it, otherwise the default branch."""
    if git(cwd, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/develop") is not None:
        return "develop"
    head = (git(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "").strip()
    if head.startswith("origin/"):
        return head[len("origin/"):]
    for name in ("main", "master"):
        if git(cwd, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}") is not None:
            return name
    return "main"


def protected_branches(cwd):
    """Branch patterns the agent never commits or pushes to.

    A repository can replace the defaults with `git config git-guard.protectedBranches "main stable/*"`.
    """
    configured = (git(cwd, "config", "--get", "git-guard.protectedBranches") or "").replace(",", " ").split()
    return tuple(configured) or DEFAULT_PROTECTED_BRANCHES


def is_protected(branch, patterns):
    return bool(branch) and any(fnmatch.fnmatchcase(branch, pattern) for pattern in patterns)


def is_generated_branch(branch):
    return bool(GENERATED_BRANCH.search(branch))
