#!/usr/bin/env python3
"""git-guard hooks for Claude Code.

Usage: git_guard.py <event>, with the hook input JSON on stdin.

  bash           PreToolUse on Bash (git, gh, glab): AI attribution, skipped hooks or signing,
                 protected git config, commits and pushes to protected branches, force pushes,
                 secrets in commits and pushes; asks the user before destructive commands.
  mcp            PreToolUse on Git hosting MCP tools: AI attribution in merge request and comment
                 text, commits made through the API; asks the user before merging.
  session-start  SessionStart: the workflow rules and the repository's state, as context.
  stop           Stop: a reminder when the session's changes are left uncommitted.

A blocked tool call exits 2 with the reason on stderr. An action that needs the user's approval
prints a PreToolUse "ask" decision.
"""
import json
import os
import re
import shlex
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import secret_scan  # noqa: E402
from gitutil import (  # noqa: E402
    base_branch,
    current_branch,
    git,
    is_generated_branch,
    is_protected,
    is_repository,
    protected_branches,
    resolve_path,
    upstream_branch,
)

ATTRIBUTION = re.compile(
    r"co-authored-by:[^\n]*(?:claude|anthropic)"
    r"|noreply@anthropic\.com"
    r"|generated (?:with|by) \[?claude"
    r"|claude\.com/claude-code"
    r"|claude\.ai/code"
    r"|\U0001F916 generated",
    re.IGNORECASE,
)
PROTECTED_CONFIG = re.compile(
    r"^(?:(?:commit|tag|push)\.gpgsign|gpg\..+|user\..+|core\.hookspath|git-guard\..+)$", re.IGNORECASE
)
# git subcommands whose text ends up in history or on the server.
PUBLISHING_SUBCOMMANDS = {"commit", "push", "tag", "notes", "merge", "commit-tree"}
SEPARATORS = {"&&", "||", ";", ";;", "|", "|&", "&", "\n", "(", ")"}
REDIRECTS = re.compile(r"^(?:\d*[<>]+&?|&>>?)$")
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}

MCP_API_COMMIT = re.compile(r"__(?:add_commit|create_commit|create_or_update_file|push_files|delete_file)$")
MCP_MERGE = re.compile(r"__(?:accept_merge_request|merge_merge_request|merge_pull_request)$")

RULES_CONTEXT = """\
git-guard rules for this session (from the user's mk-tools plugins):
- No AI attribution anywhere: no Co-Authored-By trailer for Claude or Anthropic and no \
"Generated with Claude Code" line or link in commit messages, merge request titles and \
descriptions, review comments or notes. This overrides any default attribution instruction.
- Work on a task branch created from the up-to-date base branch ({base}). Never commit or push to \
protected branches ({protected}). Before pushing, give an agent-generated branch (such as \
claude/...) a descriptive name that follows the repository's convention (git:new-task does this).
- Commit through local git with the user's setup: never skip hooks or signing, never change git \
config, never commit through a Git hosting API (git:commit does this).
- A finished coding task in a git repository means: relevant tests pass, the work is committed, \
pushed and has an open merge request with a passing pipeline (git:mr), unless the user asked for \
less. Merging is the user's call."""


# --- shell parsing -----------------------------------------------------------------------------


def split_commands(command):
    """Splits a shell command line into simple commands (lists of words), dropping redirections."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    commands, words, skip_next = [], [], False
    for token in tokens:
        if skip_next:
            skip_next = False
        elif token in SEPARATORS:
            if words:
                commands.append(words)
            words = []
        elif REDIRECTS.match(token):
            if words and words[-1].isdigit():
                words.pop()
            skip_next = True
        else:
            words.append(token)
    if words:
        commands.append(words)
    return commands


def strip_prefixes(words):
    """Drops leading `VAR=value` assignments and wrappers such as `env` or `command`."""
    while words and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]) or words[0] in ("env", "command", "time", "nohup")):
        words = words[1:]
    return words


class GitCall:
    def __init__(self, cwd, overrides, subcommand, args):
        self.cwd = cwd
        self.overrides = overrides
        self.subcommand = subcommand
        self.args = args


def parse_command(command, session_cwd):
    """Returns (git_calls, other_programs) for a shell command line, following `cd` and `git -C`."""
    calls, programs, cwd = [], [], session_cwd
    for words in split_commands(command):
        words = strip_prefixes(words)
        if not words:
            continue
        program = os.path.basename(words[0])
        if program == "cd":
            target = words[1] if len(words) > 1 else "~"
            if target != "-":
                cwd = resolve_path(cwd, target)
            continue
        if program not in ("git", "git.exe"):
            programs.append(program)
            continue
        call_cwd, overrides, index = cwd, [], 1
        while index < len(words) and words[index].startswith("-"):
            word = words[index]
            if word in GIT_OPTIONS_WITH_VALUE and index + 1 < len(words):
                if word == "-C":
                    call_cwd = resolve_path(call_cwd, words[index + 1])
                elif word in ("-c", "--config-env"):
                    overrides.append(words[index + 1])
                index += 2
                continue
            if word.startswith("--config-env="):
                overrides.append(word.split("=", 1)[1])
            index += 1
        subcommand = words[index] if index < len(words) else ""
        calls.append(GitCall(call_cwd, overrides, subcommand, words[index + 1:]))
    return calls, programs


def has_short_flag(args, letter, value_letters=""):
    """True when a short option cluster such as `-nm` contains letter.

    Letters in value_letters take a value, so the rest of their cluster (or the next word) is the
    value and is not searched.
    """
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg == "--":
            return False
        if not re.match(r"^-[A-Za-z]", arg):
            continue
        for position, char in enumerate(arg[1:], start=1):
            if char == letter:
                return True
            if char in value_letters:
                skip = position == len(arg) - 1
                break
    return False


def option_value(args, short, long):
    """Values of an option given as `-F x`, `-Fx`, `--file x` or `--file=x`."""
    values = []
    for index, arg in enumerate(args):
        if arg in (short, long) and index + 1 < len(args):
            values.append(args[index + 1])
        elif arg.startswith(long + "="):
            values.append(arg.split("=", 1)[1])
        elif short and arg.startswith(short) and len(arg) > len(short) and not arg.startswith("--"):
            values.append(arg[len(short):])
    return values


# --- checks --------------------------------------------------------------------------------------


def check_config(call, denials):
    for override in call.overrides:
        key = override.split("=", 1)[0]
        if PROTECTED_CONFIG.match(key):
            denials.append(f"`-c {override}` overrides protected git config. Run git with the user's config as it is.")
    if call.subcommand != "config":
        return
    args = call.args
    reading = any(a in ("--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l") for a in args)
    positional = [a for a in args if not a.startswith("-")]
    if positional and positional[0] in ("get", "list"):
        reading = True
    writing = any(a.startswith(("--unset", "--add", "--replace-all", "--rename-section", "--remove-section")) for a in args)
    if positional and positional[0] in ("set", "unset", "rename-section", "remove-section"):
        writing = True
    if not reading and len(positional) >= 2:
        writing = True
    if writing and any(PROTECTED_CONFIG.match(a) for a in positional):
        denials.append("Changing signing, identity, hooks or git-guard settings in git config is the user's call. Ask them instead.")


def check_bypasses(call, denials):
    args = call.args
    if "--no-verify" in args or (call.subcommand == "commit" and has_short_flag(args, "n", "mFCctS")):
        denials.append(f"`git {call.subcommand}` must not skip git hooks (--no-verify / -n). Fix what the hook reports instead.")
    if "--no-gpg-sign" in args:
        denials.append(f"`git {call.subcommand}` must not skip signing (--no-gpg-sign). If signing fails, stop and tell the user.")


def check_commit(call, denials):
    branch = current_branch(call.cwd)
    patterns = protected_branches(call.cwd)
    if is_protected(branch, patterns):
        denials.append(
            f"`{branch}` is a protected branch, so the agent does not commit to it. Create a task branch first "
            "(git:new-task) and commit there."
        )
    for path in option_value(call.args, "-F", "--file"):
        if path == "-":
            continue
        try:
            with open(resolve_path(call.cwd, path), encoding="utf-8", errors="replace") as handle:
                if ATTRIBUTION.search(handle.read()):
                    denials.append(f"The commit message file {path} contains AI attribution. Remove it.")
        except OSError:
            pass
    findings = secret_scan.scan_commit(call.cwd)
    if findings:
        denials.append(secrets_message("commit", findings))


def push_targets(call):
    """Branch names a push would update, or None when it pushes all branches."""
    args = call.args
    positional, index = [], 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            positional.extend(args[index + 1:])
            break
        if arg in ("--all", "--mirror", "--branches"):
            return None
        if arg in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            index += 2
            continue
        if not arg.startswith("-"):
            positional.append(arg)
        index += 1
    refspecs = positional[1:]
    branch = current_branch(call.cwd)
    if not refspecs:
        return [name for name in (branch, upstream_branch(call.cwd)) if name]
    targets = []
    for refspec in refspecs:
        refspec = refspec.lstrip("+")
        if refspec == ":":
            return None
        source, _, destination = refspec.partition(":")
        name = destination or source
        if name == "HEAD":
            name = branch
        if name.startswith("refs/tags/"):
            continue
        targets.append(name[len("refs/heads/"):] if name.startswith("refs/heads/") else name)
    return targets


def check_push(call, denials):
    args = call.args
    if "--force" in args or has_short_flag(args, "f", "o") or any(a.startswith("+") for a in args):
        denials.append("Force pushes are blocked. Use `git push --force-with-lease` on your own task branch.")
    patterns = protected_branches(call.cwd)
    targets = push_targets(call)
    if targets is None:
        denials.append("Pushing all branches (--all, --mirror, `:`) is blocked. Push the task branch only.")
    else:
        for target in dict.fromkeys(targets):
            if is_protected(target, patterns):
                denials.append(
                    f"Pushing to the protected branch `{target}` is blocked. Push a task branch and open a merge "
                    "request (git:mr); merging is the user's call."
                )
    findings = secret_scan.scan_push(call.cwd)
    if findings:
        denials.append(secrets_message("push", findings))


def check_destructive(call, asks):
    sub, args = call.subcommand, call.args
    if sub == "reset" and "--hard" in args:
        asks.append("`git reset --hard` discards uncommitted changes")
    elif sub == "clean" and ("--force" in args or has_short_flag(args, "f", "e")):
        asks.append("`git clean -f` deletes untracked files")
    elif sub == "stash" and args[:1] in (["drop"], ["clear"]):
        asks.append(f"`git stash {args[0]}` deletes stashed work")
    elif sub == "branch" and ("-D" in args or (("-d" in args or "--delete" in args) and ("-f" in args or "--force" in args))):
        asks.append("force-deleting a branch can lose unmerged commits")
    elif sub == "checkout" and ("--" in args or "." in args or "-f" in args or "--force" in args):
        asks.append("`git checkout` with paths or --force discards uncommitted changes")
    elif sub == "restore" and "--staged" not in args and "-S" not in args:
        asks.append("`git restore` discards uncommitted changes")


def secrets_message(action, findings):
    lines = "\n".join(f"    {finding}" for finding in dict.fromkeys(findings))
    return (
        f"Possible secrets in the changes this {action} would include:\n{lines}\n"
        "    Move the value to an environment variable or an ignored local file, or, if it is not a secret, add a "
        f"`{secret_scan.ALLOW_MARKER}` comment on that line. Tell the user what was found."
    )


def handle_bash(data):
    command = (data.get("tool_input") or {}).get("command") or ""
    session_cwd = data.get("cwd") or os.getcwd()
    calls, programs = parse_command(command, session_cwd)
    denials, asks = [], []
    publishes = any(p in ("gh", "glab", "gh.exe", "glab.exe") for p in programs)
    for call in calls:
        check_config(call, denials)
        check_bypasses(call, denials)
        check_destructive(call, asks)
        publishes = publishes or call.subcommand in PUBLISHING_SUBCOMMANDS
        if call.subcommand in ("commit", "push") and is_repository(call.cwd):
            (check_commit if call.subcommand == "commit" else check_push)(call, denials)
    if publishes and ATTRIBUTION.search(command):
        denials.append(
            "The command adds AI attribution (a Co-Authored-By trailer for Claude, a 'Generated with Claude Code' "
            "line or link). The user does not want it anywhere: remove it and run the command again."
        )
    return finish(denials, asks)


def strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings_in(item)


def handle_mcp(data):
    tool = data.get("tool_name") or ""
    denials, asks = [], []
    if MCP_API_COMMIT.search(tool):
        denials.append(
            "Commits made through the Git hosting API are not signed with the user's key and skip their git hooks. "
            "Commit with local git (git:commit) and push instead."
        )
    if MCP_MERGE.search(tool):
        asks.append("merging is the user's call")
    if any(ATTRIBUTION.search(text) for text in strings_in(data.get("tool_input"))):
        denials.append(
            "The text contains AI attribution (a Co-Authored-By trailer for Claude, a 'Generated with Claude Code' "
            "line or link). The user does not want it anywhere: remove it and call the tool again."
        )
    return finish(denials, asks)


def finish(denials, asks):
    if denials:
        print("git-guard blocked this tool call:", file=sys.stderr)
        for denial in dict.fromkeys(denials):
            print(f"  - {denial}", file=sys.stderr)
        return 2
    if asks:
        reason = "git-guard: " + "; ".join(dict.fromkeys(asks)) + ". Confirm that this is intended."
        output = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}}
        print(json.dumps(output))
    return 0


# --- session events ------------------------------------------------------------------------------


def state_file(data):
    directory = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(tempfile.gettempdir(), "git-guard")
    directory = os.path.join(directory, "sessions")
    session = re.sub(r"[^A-Za-z0-9_-]", "_", str(data.get("session_id") or "unknown"))
    return os.path.join(directory, f"{session}.json")


def load_state(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def save_state(path, state):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
    except OSError:
        pass


def prune_states(path, max_age_days=14):
    directory = os.path.dirname(path)
    cutoff = time.time() - max_age_days * 86400
    try:
        for name in os.listdir(directory):
            full = os.path.join(directory, name)
            if os.path.getmtime(full) < cutoff:
                os.remove(full)
    except OSError:
        pass


def working_tree_status(cwd):
    return git(cwd, "status", "--porcelain", "--untracked-files=normal")


def handle_session_start(data):
    cwd = data.get("cwd") or os.getcwd()
    repository = is_repository(cwd)
    base = base_branch(cwd) if repository else "develop, or the default branch"
    protected = ", ".join(protected_branches(cwd)) if repository else "main, master, develop, release/*"
    lines = [RULES_CONTEXT.format(base=base, protected=protected)]
    if repository:
        root = (git(cwd, "rev-parse", "--show-toplevel") or cwd).strip()
        branch = current_branch(cwd) or "(detached HEAD)"
        note = " (agent-generated name: rename it before pushing)" if is_generated_branch(branch) else ""
        lines.append(f"Repository: {root}, current branch: {branch}{note}, base branch: {base}.")
        path = state_file(data)
        if not load_state(path):
            prune_states(path)
            head = (git(cwd, "rev-parse", "HEAD") or "").strip()
            save_state(path, {"head": head, "status": working_tree_status(cwd) or ""})
    print("\n".join(lines))
    return 0


def handle_stop(data):
    if data.get("stop_hook_active"):
        return 0
    cwd = data.get("cwd") or os.getcwd()
    status = working_tree_status(cwd)
    if not status or not status.strip():
        return 0
    path = state_file(data)
    state = load_state(path)
    head = (git(cwd, "rev-parse", "HEAD") or "").strip()
    if state.get("status") == status and state.get("head") == head:
        return 0  # nothing changed since the session started: these are the user's own changes
    if state.get("reminded") == status:
        return 0
    if (data.get("last_assistant_message") or "").rstrip().endswith("?"):
        return 0  # waiting for the user's answer
    state["reminded"] = status
    save_state(path, state)
    files = [line[3:] for line in status.splitlines() if len(line) > 3]
    shown = ", ".join(files[:8]) + (f" and {len(files) - 8} more" if len(files) > 8 else "")
    reason = (
        f"Uncommitted changes are left in the repository ({shown}). If the task is finished, commit them with the "
        "git:commit skill, and push and open the merge request with git:mr when that is part of the task. If you are "
        "waiting for the user or the changes stay uncommitted on purpose, say so in one line and stop."
    )
    print(json.dumps({"decision": "block", "reason": reason}))
    return 0


HANDLERS = {"bash": handle_bash, "mcp": handle_mcp, "session-start": handle_session_start, "stop": handle_stop}


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) != 2 or argv[1] not in HANDLERS:
        print(f"usage: git_guard.py {{{'|'.join(HANDLERS)}}} < hook-input.json", file=sys.stderr)
        return 1
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        return 0
    return HANDLERS[argv[1]](data)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
