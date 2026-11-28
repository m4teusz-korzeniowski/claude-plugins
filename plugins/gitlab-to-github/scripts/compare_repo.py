#!/usr/bin/env python3
"""Compare a repository moved to GitHub with its source: refs, default branch, commit signatures.

Covers checklist items G1-G5. Read-only: it runs `git ls-remote`, `git cat-file`, `git rev-list`
and GET requests through `gh api`, and changes nothing. The source commits must be present in the
local clone (fetched from the source remote).

Whether a commit is signed is read from the raw commit (its `gpgsig` header), so the result does not
depend on the local signature verification setup. A signed commit that GitHub does not show as
Verified fails the comparison when its committer email is one of the user's (`--email`); signed
commits of other people are reported as warnings, since the user cannot fix them.

A target branch whose SHA differs is looked up with GitHub's compare API. When the source tip is an
ancestor of it (a content pull request merged after the push), it is reported as ahead and its
source commits are still checked; it passes only for branches given with `--allow-ahead`.

Exit code: 0 when everything matches, 1 on a mismatch, 2 when the comparison could not run.
"""
import argparse
import json
import subprocess
import sys

SHOWN_PER_PROBLEM = 20
# Up to this many unchecked commits per head are looked up one by one; more are paged.
SINGLE_LOOKUP_LIMIT = 30
VERIFICATION_JQ = ('[.sha, (.commit.verification.verified | tostring), '
                   '(.commit.verification.reason // "")] | @tsv')


class CompareError(Exception):
    pass


def run(args, cwd=None, stdin=None):
    result = subprocess.run(args, cwd=cwd, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise CompareError("{} failed: {}".format(" ".join(args[:3]),
                                                  result.stderr.decode("utf-8", "replace").strip()))
    return result.stdout if stdin is not None else result.stdout.decode("utf-8", "replace")


def parse_ls_remote(text):
    """Branches and tags from `git ls-remote --symref` output, plus the branch HEAD points to.

    Peeled entries of annotated tags (`refs/tags/v1^{}`) are kept, so a tag compares by its own
    object and by the commit it points to.
    """
    refs, head = {}, None
    for line in text.splitlines():
        if line.startswith("ref: "):
            target, _, name = line[len("ref: "):].partition("\t")
            if name == "HEAD":
                head = target[len("refs/heads/"):] if target.startswith("refs/heads/") else target
            continue
        sha, _, name = line.partition("\t")
        if name.startswith(("refs/heads/", "refs/tags/")):
            refs[name] = sha
    return refs, head


def diff_refs(source, target, ignored_branches=()):
    """Refs missing on the target, different on the target, and extra on the target."""
    ignored = {"refs/heads/" + name for name in ignored_branches}
    missing = sorted(name for name in source if name not in target)
    different = sorted(name for name in source if name in target and source[name] != target[name])
    extra = sorted(name for name in target if name not in source and name not in ignored)
    return missing, different, extra


def split_ahead(different, statuses, allowed_branches=()):
    """(different, ahead, allowed): branches ahead of the source are taken out of `different`.

    `statuses` maps a ref to `(status, ahead_by)` from GitHub's compare API; `ahead` lists
    `(ref, ahead_by)` and `allowed` the refs of those whose branch is in `allowed_branches`.
    """
    allowed_refs = {"refs/heads/" + name for name in allowed_branches}
    ahead = [(name, statuses[name][1]) for name in different
             if statuses.get(name, ("",))[0] == "ahead"]
    ahead_refs = {name for name, _ in ahead}
    return ([name for name in different if name not in ahead_refs], ahead,
            sorted(name for name in ahead_refs if name in allowed_refs))


def commit_heads(source, target, ahead=()):
    """Commits to check, as (ref, sha): matching branches and branches ahead on the target first,
    then commits of matching tags. For a branch ahead, the source tip is checked."""
    ahead = set(ahead)
    heads = [(name, sha) for name, sha in sorted(source.items())
             if name.startswith("refs/heads/") and (target.get(name) == sha or name in ahead)]
    for name, sha in sorted(source.items()):
        if not name.startswith("refs/tags/") or name.endswith("^{}") or target.get(name) != sha:
            continue
        heads.append((name, source.get(name + "^{}", sha)))
    return heads


def commit_info(raw):
    """(signed, committer email) from the raw bytes of a commit object."""
    header = raw.split(b"\n\n", 1)[0]
    signed, email = False, ""
    for line in header.split(b"\n"):
        if line.startswith((b"gpgsig ", b"gpgsig-sha256 ")):
            signed = True
        elif line.startswith(b"committer "):
            start, end = line.find(b"<"), line.find(b">")
            if 0 <= start < end:
                email = line[start + 1:end].decode("utf-8", "replace").lower()
    return signed, email


def parse_batch(data):
    """sha -> raw commit from `git cat-file --batch` output; other object types are skipped."""
    objects, position = {}, 0
    while position < len(data):
        end = data.index(b"\n", position)
        fields = data[position:end].split(b" ")
        position = end + 1
        if len(fields) != 3:
            continue  # "<sha> missing"
        size = int(fields[2])
        if fields[1] == b"commit":
            objects[fields[0].decode()] = data[position:position + size]
        position += size + 1
    return objects


def parse_verification(text):
    """sha -> (verified, reason) from `gh api --jq` TSV lines."""
    result = {}
    for line in text.splitlines():
        if not line:
            continue
        sha, verified, reason = (line.split("\t") + ["", ""])[:3]
        result[sha] = (verified == "true", reason)
    return result


def classify(signed, email, verified, reason, own_emails):
    """Verdict for one commit."""
    if verified:
        return "verified"
    if not signed:
        return "unsigned"
    if email in own_emails:
        return "not-verified:" + (reason or "unknown")
    return "foreign-not-verified:" + (reason or "unknown")


def summarize(verdicts):
    """Counts per verdict kind, the failing commits and the warnings."""
    counts = {}
    for verdict in verdicts.values():
        key = verdict.split(":", 1)[0]
        counts[key] = counts.get(key, 0) + 1
    problems = sorted((sha, verdict) for sha, verdict in verdicts.items()
                      if verdict.startswith(("not-verified", "missing-on-target")))
    warnings = sorted((sha, verdict) for sha, verdict in verdicts.items()
                      if verdict.startswith("foreign-not-verified"))
    return counts, problems, warnings


def rev_list(repo, include, exclude=()):
    if not include:
        return []
    args = ["git", "rev-list"] + list(include)
    if exclude:
        args += ["--not"] + list(exclude)
    return run(args, cwd=repo).split()


def local_commits(repo, heads):
    """sha -> (signed, committer email) for every commit reachable from the heads."""
    shas = rev_list(repo, sorted(set(heads)))
    raw = parse_batch(run(["git", "cat-file", "--batch"], cwd=repo,
                          stdin="".join(sha + "\n" for sha in shas).encode()))
    missing = [sha for sha in shas if sha not in raw]
    if missing:
        raise CompareError("commits missing in the local clone, fetch the source first: "
                           + ", ".join(sha[:12] for sha in missing[:5]))
    return {sha: commit_info(raw[sha]) for sha in shas}


def github_verification(repo, target, heads):
    """sha -> (verified, reason) for every commit reachable from the heads, with few API calls.

    For each head only the commits not reachable from the heads already checked are looked up:
    one by one when they are few, otherwise by paging the history from that head.
    """
    seen, checked = {}, []
    for _, head in heads:
        needed = set(rev_list(repo, [head], checked)) - set(seen)
        checked.append(head)
        if not needed:
            continue
        if len(needed) <= SINGLE_LOOKUP_LIMIT:
            for sha in sorted(needed):
                seen.update(parse_verification(run(
                    ["gh", "api", "repos/{}/commits/{}".format(target, sha), "--jq", VERIFICATION_JQ])))
            continue
        page = 1
        while not needed <= set(seen):
            batch = parse_verification(run(
                ["gh", "api", "repos/{}/commits?sha={}&per_page=100&page={}".format(target, head, page),
                 "--jq", ".[] | " + VERIFICATION_JQ]))
            if not batch:
                break
            seen.update(batch)
            page += 1
    return seen


def compare_status(target, base, head):
    """(status, ahead_by) of `head` against `base` on GitHub; ("diverged", 0) when GitHub lacks base."""
    try:
        text = run(["gh", "api", "repos/{}/compare/{}...{}".format(target, base, head),
                    "--jq", "[.status, .ahead_by] | @tsv"])
    except CompareError as error:
        if "HTTP 404" in str(error) or "HTTP 422" in str(error):
            return "diverged", 0
        raise
    status, _, ahead_by = text.strip().partition("\t")
    return status, int(ahead_by or 0)


def compare(repo, source, target, target_url=None, ignored_branches=(), own_emails=(),
            allowed_ahead=()):
    target_url = target_url or "git@github.com:{}.git".format(target)
    source_refs, source_head = parse_ls_remote(run(["git", "ls-remote", "--symref", source], cwd=repo))
    target_refs, target_head = parse_ls_remote(run(["git", "ls-remote", "--symref", target_url], cwd=repo))
    missing, different, extra = diff_refs(source_refs, target_refs, ignored_branches)
    statuses = {name: compare_status(target, source_refs[name], target_refs[name])
                for name in different if name.startswith("refs/heads/")}
    different, ahead, allowed = split_ahead(different, statuses, allowed_ahead)

    heads = commit_heads(source_refs, target_refs, [name for name, _ in ahead])
    default_ref = "refs/heads/{}".format(source_head)
    heads.sort(key=lambda item: item[0] != default_ref)
    local = local_commits(repo, [sha for _, sha in heads]) if heads else {}
    remote = github_verification(repo, target, heads) if heads else {}
    emails = {email.lower() for email in own_emails}
    verdicts = {}
    for sha, (signed, email) in local.items():
        if sha in remote:
            verdicts[sha] = classify(signed, email, remote[sha][0], remote[sha][1], emails)
        else:
            verdicts[sha] = "missing-on-target"
    counts, problems, warnings = summarize(verdicts)

    return {
        "target": target,
        "branches": sum(1 for name in source_refs if name.startswith("refs/heads/")),
        "tags": sum(1 for name in source_refs if name.startswith("refs/tags/") and not name.endswith("^{}")),
        "missing": missing,
        "different": different,
        "ahead": [{"ref": name, "commits": count, "allowed": name in allowed} for name, count in ahead],
        "extra": extra,
        "default_branch": {"source": source_head, "target": target_head},
        "signatures": counts,
        "signature_problems": problems,
        "signature_warnings": warnings,
        "ok": (not (missing or different or extra or problems) and len(allowed) == len(ahead)
               and source_head == target_head),
    }


def render(result):
    lines = ["Repository: " + result["target"]]
    ahead = result.get("ahead", [])
    refs_ok = not (result["missing"] or result["different"] or result["extra"]
                   or any(not item["allowed"] for item in ahead))
    lines.append("Refs: {} ({} branches, {} tags)".format("OK" if refs_ok else "MISMATCH",
                                                         result["branches"], result["tags"]))
    for label in ("missing", "different", "extra"):
        names = [name for name in result[label] if not name.endswith("^{}")]
        for name in names[:SHOWN_PER_PROBLEM]:
            lines.append("  {} on target: {}".format(label, name))
    for item in ahead[:SHOWN_PER_PROBLEM]:
        lines.append("  ahead on target: {} by {} commit(s) on top of the source{}".format(
            item["ref"], item["commits"], " (allowed)" if item["allowed"] else ""))
    heads = result["default_branch"]
    lines.append("Default branch: {} -> {} {}".format(heads["source"], heads["target"],
                                                       "OK" if heads["source"] == heads["target"] else "MISMATCH"))
    counts = result["signatures"]
    lines.append("Signatures: {} commits: {} verified, {} unsigned in the source, {} of the user's "
                 "signed but NOT verified, {} signed by others and not verified, {} missing on "
                 "GitHub".format(sum(counts.values()), counts.get("verified", 0), counts.get("unsigned", 0),
                                 counts.get("not-verified", 0), counts.get("foreign-not-verified", 0),
                                 counts.get("missing-on-target", 0)))
    for sha, verdict in result["signature_problems"][:SHOWN_PER_PROBLEM]:
        lines.append("  FAIL {} {}".format(sha[:12], verdict))
    for sha, verdict in result["signature_warnings"][:SHOWN_PER_PROBLEM]:
        lines.append("  WARN {} {}".format(sha[:12], verdict))
    lines.append("Result: " + ("PASS" if result["ok"] else "FAIL"))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="local clone holding the source commits")
    parser.add_argument("--source", required=True, help="source remote name or URL (GitLab)")
    parser.add_argument("--target", required=True, help="GitHub repository as owner/name")
    parser.add_argument("--target-url", help="target git URL (default: SSH URL of --target)")
    parser.add_argument("--ignore-branch", action="append", default=[],
                        help="target branch created by the migration itself (repeatable)")
    parser.add_argument("--allow-ahead", action="append", default=[],
                        help="branch that may be ahead of the source on the target, such as the base "
                             "of a merged content pull request (repeatable)")
    parser.add_argument("--email", action="append", default=[],
                        help="the user's committer email (repeatable; default: git config user.email)")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    try:
        emails = args.email or [run(["git", "config", "--get", "user.email"], cwd=args.repo).strip()]
        result = compare(args.repo, args.source, args.target, args.target_url, args.ignore_branch, emails,
                         args.allow_ahead)
    except CompareError as error:
        print("ERROR: {}".format(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2) if args.json else render(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
