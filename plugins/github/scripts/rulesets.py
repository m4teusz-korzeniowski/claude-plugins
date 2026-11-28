#!/usr/bin/env python3
"""Protect branches of a GitHub repository with one branch ruleset, through `gh api`.

inspect  Read-only facts for choosing what to protect: default branch, visibility, suggested
         branches, existing branch rulesets, checks that ran on recent pull requests and whether
         the recent history of the default branch is signed.
plan     The ruleset for the given branches, merged into an existing one: branches, rules and
         required checks are only added, never removed; enforcement and the bypass list are kept.
         Read-only; `--out` writes the plan for `apply`.
apply    Sends a plan written by `plan --out` (POST for a new ruleset, PUT for an existing one) and
         prints the ruleset as GitHub stored it.

Baseline rules: deletion, non_fast_forward and pull_request with no required approvals (an owner
working alone cannot approve their own pull requests). Required checks and signed commits are
added when asked for. The `update` rule is never added: it also blocks merging pull requests.

Exit code: 0 on success, 2 when something could not be read, planned or written.
"""
import argparse
import copy
import json
import subprocess
import sys

DEFAULT_NAME = "protected-branches"
PER_PAGE = 100
RECENT_PULLS = 5
SIGNATURE_SAMPLE = 30
COMMON_BRANCHES = ("main", "master", "develop", "development")
COMMON_PREFIXES = ("release/", "hotfix/")
BODY_FIELDS = ("name", "target", "enforcement", "conditions", "rules", "bypass_actors")
PULL_REQUEST_PARAMETERS = {
    "required_approving_review_count": 0,
    "dismiss_stale_reviews_on_push": False,
    "require_code_owner_review": False,
    "require_last_push_approval": False,
    "required_review_thread_resolution": False,
}


class RulesetError(Exception):
    pass


def gh(args, stdin=None):
    result = subprocess.run(["gh"] + args, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise RulesetError("gh {} failed: {}".format(" ".join(args[:4]),
                                                    result.stderr.decode("utf-8", "replace").strip()))
    return result.stdout.decode("utf-8", "replace")


def get(path):
    return json.loads(gh(["api", path]))


def get_all(path):
    """Every item of a paged list endpoint."""
    items, page = [], 1
    separator = "&" if "?" in path else "?"
    while True:
        batch = get("{}{}per_page={}&page={}".format(path, separator, PER_PAGE, page))
        items.extend(batch)
        if len(batch) < PER_PAGE:
            return items
        page += 1


def ref_pattern(branch):
    """`main` -> `refs/heads/main`; `~DEFAULT_BRANCH`, `~ALL` and full refs stay as they are."""
    if branch.startswith(("~", "refs/")):
        return branch
    return "refs/heads/" + branch


def short_name(ref):
    return ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref


def suggest_branches(default_branch, branches, rulesets):
    """Branches worth protecting: the default, those rulesets already cover, common long-lived ones."""
    suggested = [default_branch]
    for ruleset in rulesets:
        suggested.extend(short_name(ref) for ref in ruleset.get("include", []))
    suggested.extend(name for name in COMMON_BRANCHES if name in branches)
    for prefix in COMMON_PREFIXES:
        if any(name.startswith(prefix) for name in branches):
            suggested.append(prefix + "**")
    unique = []
    for name in suggested:
        if name and name not in unique:
            unique.append(name)
    return unique


def summarize_ruleset(ruleset):
    ref_name = ruleset.get("conditions", {}).get("ref_name", {})
    return {
        "id": ruleset["id"],
        "name": ruleset["name"],
        "source_type": ruleset.get("source_type"),
        "enforcement": ruleset.get("enforcement"),
        "include": ref_name.get("include", []),
        "exclude": ref_name.get("exclude", []),
        "rules": ruleset.get("rules", []),
        "bypass_actors": ruleset.get("bypass_actors", []),
    }


def branch_rulesets(repo):
    """Branch rulesets that apply to the repository, with their rules (the list omits them)."""
    listed = get_all("repos/{}/rulesets?targets=branch".format(repo))
    return [summarize_ruleset(get("repos/{}/rulesets/{}".format(repo, item["id"]))) for item in listed]


def recent_checks(repo):
    """Checks that ran on the heads of the most recently updated pull requests, newest first.

    Only these can be required safely: a required check that never runs on a pull request blocks
    its merge forever.
    """
    pulls = get("repos/{}/pulls?state=all&sort=updated&direction=desc&per_page={}".format(repo, RECENT_PULLS))
    checks = {}
    for pull in pulls:
        sha = pull["head"]["sha"]
        runs = get("repos/{}/commits/{}/check-runs?per_page={}".format(repo, sha, PER_PAGE))["check_runs"]
        for check in runs:
            checks.setdefault(check["name"], {
                "name": check["name"], "app_id": (check.get("app") or {}).get("id"),
                "app": (check.get("app") or {}).get("slug"), "conclusion": check.get("conclusion"),
                "pull_request": pull["number"]})
        for status in get("repos/{}/commits/{}/status".format(repo, sha)).get("statuses", []):
            checks.setdefault(status["context"], {
                "name": status["context"], "app_id": None, "app": None,
                "conclusion": status.get("state"), "pull_request": pull["number"]})
    return list(checks.values())


def signature_sample(repo, branch):
    """How many of the latest commits on `branch` GitHub shows as Verified, and which are not.

    The signed-commits rule checks only commits pushed after it is added, so old unsigned commits
    (merges made by another host, for example) don't block anything; recent ones show whether the
    people pushing sign their commits.
    """
    commits = get("repos/{}/commits?sha={}&per_page={}".format(repo, branch, SIGNATURE_SAMPLE))
    unverified = []
    for commit in commits:
        verification = commit["commit"].get("verification") or {}
        if not verification.get("verified"):
            committer = commit["commit"].get("committer") or {}
            unverified.append({"sha": commit["sha"], "date": committer.get("date"),
                               "committer": "{} <{}>".format(committer.get("name"), committer.get("email")),
                               "reason": verification.get("reason")})
    return {"branch": branch, "checked": len(commits), "verified": len(commits) - len(unverified),
            "unverified": unverified}


def inspect(repo):
    info = get("repos/{}".format(repo))
    branches = [branch["name"] for branch in get_all("repos/{}/branches".format(repo))]
    rulesets = branch_rulesets(repo)
    return {
        "repository": info["full_name"],
        "visibility": info.get("visibility"),
        "owner_type": info.get("owner", {}).get("type"),
        "default_branch": info["default_branch"],
        "branch_count": len(branches),
        "suggested_branches": suggest_branches(info["default_branch"], branches, rulesets),
        "rulesets": rulesets,
        "checks": recent_checks(repo),
        "signatures": signature_sample(repo, info["default_branch"]),
    }


def choose_ruleset(rulesets, name, ruleset_id=None):
    """The repository-level ruleset to update: the one with `ruleset_id`, else the one named `name`."""
    own = [ruleset for ruleset in rulesets if ruleset.get("source_type") in (None, "Repository")]
    if ruleset_id is not None:
        for ruleset in rulesets:
            if ruleset["id"] == ruleset_id:
                if ruleset not in own:
                    raise RulesetError("ruleset {} belongs to the {} and can't be changed here".format(
                        ruleset_id, (ruleset.get("source_type") or "owner").lower()))
                return ruleset
        raise RulesetError("no branch ruleset with id {}".format(ruleset_id))
    named = [ruleset for ruleset in own if ruleset["name"] == name]
    return named[0] if named else None


def resolve_checks(names, known_checks, existing_contexts=()):
    """Required check entries for `names`, bound to the app that reported each check."""
    known = {check["name"]: check for check in known_checks}
    entries, unseen = [], []
    for name in names:
        if name in known:
            entry = {"context": name}
            if known[name].get("app_id") is not None:
                entry["integration_id"] = known[name]["app_id"]
            entries.append(entry)
        elif name in existing_contexts:
            entries.append({"context": name})
        else:
            unseen.append(name)
    if unseen:
        raise RulesetError("these checks did not run on any of the last {} pull requests, so requiring "
                           "them would block every merge: {}".format(RECENT_PULLS, ", ".join(unseen)))
    return entries


def body_from(existing, name):
    body = {"name": name, "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": [], "exclude": []}}, "rules": [], "bypass_actors": []}
    if existing:
        body["name"] = existing["name"]
        body["enforcement"] = existing.get("enforcement") or "active"
        body["conditions"]["ref_name"] = {"include": list(existing.get("include", [])),
                                          "exclude": list(existing.get("exclude", []))}
        body["rules"] = copy.deepcopy(existing.get("rules", []))
        body["bypass_actors"] = copy.deepcopy(existing.get("bypass_actors", []))
    return body


def merge_ruleset(existing, name, branches, checks=(), signatures=False):
    """(body, changes, warnings): `existing` with the branches and baseline rules added."""
    body, changes, warnings = body_from(existing, name), [], []
    include = body["conditions"]["ref_name"]["include"]
    for branch in branches:
        ref = ref_pattern(branch)
        if ref not in include:
            include.append(ref)
            changes.append("protect {}".format(ref))

    wanted = [{"type": "deletion"}, {"type": "non_fast_forward"},
              {"type": "pull_request", "parameters": dict(PULL_REQUEST_PARAMETERS)}]
    if checks:
        wanted.append({"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": False, "required_status_checks": list(checks)}})
    if signatures:
        wanted.append({"type": "required_signatures"})

    rules = body["rules"]
    present = {rule["type"]: rule for rule in rules}
    for rule in wanted:
        current = present.get(rule["type"])
        if current is None:
            rules.append(rule)
            changes.append("add rule {}".format(rule["type"]))
        elif rule["type"] == "required_status_checks":
            listed = current.setdefault("parameters", {}).setdefault("required_status_checks", [])
            contexts = {entry["context"] for entry in listed}
            for entry in rule["parameters"]["required_status_checks"]:
                if entry["context"] not in contexts:
                    listed.append(entry)
                    changes.append("require check {}".format(entry["context"]))

    if "update" in present:
        warnings.append("the ruleset has an `update` rule, which also blocks merging pull requests")
    approvals = (present.get("pull_request", {}).get("parameters") or {}).get("required_approving_review_count", 0)
    if approvals:
        warnings.append("pull requests need {} approval(s); nobody can approve their own pull request".format(approvals))
    if body["enforcement"] != "active":
        warnings.append("the ruleset is {}, so none of its rules apply".format(body["enforcement"]))
    if body["bypass_actors"]:
        warnings.append("the bypass list is kept: {} actor(s) can skip these rules".format(len(body["bypass_actors"])))
    return body, changes, warnings


def plan(repo, branches, check_names=(), signatures=False, name=DEFAULT_NAME, ruleset_id=None):
    if not branches:
        raise RulesetError("name at least one branch or pattern")
    existing = choose_ruleset(branch_rulesets(repo), name, ruleset_id)
    contexts = ()
    if existing:
        for rule in existing.get("rules", []):
            if rule["type"] == "required_status_checks":
                contexts = [entry["context"] for entry in rule.get("parameters", {}).get("required_status_checks", [])]
    checks = resolve_checks(check_names, recent_checks(repo) if check_names else [], contexts)
    body, changes, warnings = merge_ruleset(existing, name, branches, checks, signatures)
    return {"repository": repo, "ruleset_id": existing["id"] if existing else None,
            "body": body, "changes": changes, "warnings": warnings}


def apply(repo, planned):
    if planned.get("repository") != repo:
        raise RulesetError("the plan is for {}, not {}".format(planned.get("repository"), repo))
    body = json.dumps({field: planned["body"][field] for field in BODY_FIELDS}).encode("utf-8")
    if planned.get("ruleset_id") is None:
        stored = json.loads(gh(["api", "-X", "POST", "repos/{}/rulesets".format(repo), "--input", "-"], body))
    else:
        stored = json.loads(gh(["api", "-X", "PUT", "repos/{}/rulesets/{}".format(repo, planned["ruleset_id"]),
                                "--input", "-"], body))
    return summarize_ruleset(stored)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("inspect").add_argument("repo", help="owner/name")
    planning = commands.add_parser("plan")
    planning.add_argument("repo", help="owner/name")
    planning.add_argument("--branch", action="append", default=[], help="branch name or pattern, repeatable")
    planning.add_argument("--check", action="append", default=[], help="required check name, repeatable")
    planning.add_argument("--signatures", action="store_true", help="require signed commits")
    planning.add_argument("--name", default=DEFAULT_NAME, help="ruleset name (default %(default)s)")
    planning.add_argument("--ruleset-id", type=int, help="update this ruleset instead of the one named --name")
    planning.add_argument("--out", help="also write the plan here, for apply")
    applying = commands.add_parser("apply")
    applying.add_argument("repo", help="owner/name")
    applying.add_argument("--file", required=True, help="plan written by plan --out")
    args = parser.parse_args(argv)

    try:
        if args.command == "inspect":
            result = inspect(args.repo)
        elif args.command == "plan":
            result = plan(args.repo, args.branch, args.check, args.signatures, args.name, args.ruleset_id)
            if args.out:
                with open(args.out, "w", encoding="utf-8") as handle:
                    json.dump(result, handle, indent=2)
        else:
            with open(args.file, encoding="utf-8") as handle:
                result = apply(args.repo, json.load(handle))
    except (RulesetError, OSError, ValueError, KeyError) as error:
        print("error: {}".format(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
