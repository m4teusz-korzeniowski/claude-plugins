"""Small git helpers shared by the git-guard scripts."""
import fnmatch
import os
import re
import subprocess

DEFAULT_PROTECTED_BRANCHES = ("main", "master", "develop", "release/*")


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


def protected_branches(cwd):
    """Branch patterns the agent never pushes to.

    A repository can replace the defaults with `git config git-guard.protectedBranches "main stable/*"`.
    """
    configured = (git(cwd, "config", "--get", "git-guard.protectedBranches") or "").replace(",", " ").split()
    return tuple(configured) or DEFAULT_PROTECTED_BRANCHES


def is_protected(branch, patterns):
    return bool(branch) and any(fnmatch.fnmatchcase(branch, pattern) for pattern in patterns)
