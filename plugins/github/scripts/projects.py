#!/usr/bin/env python3
"""Create the GitHub repositories of a new project, through `gh api`.

inspect  Read-only facts for planning: the logged-in account and its plan, organizations the user
         belongs to and whether they can create repositories there, what an owner name is (user,
         organization or still free) and whether repository names are free there.
plan     Validates a plan file written by the agent and prints what `apply` will do for each
         repository (create it, add the README to an empty one, or leave one that has commits)
         with the exact request. Read-only.
apply    Creates the repositories of the plan that don't exist yet, sets their topics and commits
         each one's README as its first commit. A repository with commits is never changed, so
         running it again continues where it stopped.

Plan file (`readme` is a Markdown file, relative to the plan file's directory or absolute):
    {"owner": "<user or organization>",
     "repositories": [{"name": "api", "description": "...", "visibility": "private",
                       "topics": ["optional"], "readme": "api.md"}]}

Organizations can't be created through the API; the user creates them on github.com first.

Exit code: 0 on success, 2 when something could not be read, planned or written.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys

PER_PAGE = 100
NEW_ORGANIZATION_URL = "https://github.com/account/organizations/new?plan=free"
NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
TOPIC = re.compile(r"^[a-z0-9][a-z0-9-]{0,49}$")
VISIBILITIES = ("private", "public", "internal")
DESCRIPTION_LIMIT = 350
README_MESSAGE = "Add README"


class ProjectError(Exception):
    pass


class NotFound(ProjectError):
    pass


def gh(args, stdin=None):
    result = subprocess.run(["gh"] + args, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip()
        if "HTTP 404" in message:
            raise NotFound(message)
        raise ProjectError("gh {} failed: {}".format(" ".join(args[:4]), message))
    return result.stdout.decode("utf-8", "replace")


def get(path):
    return json.loads(gh(["api", path]))


def get_or_none(path):
    try:
        return get(path)
    except NotFound:
        return None


def send(method, path, body):
    return json.loads(gh(["api", "-X", method, path, "--input", "-"], json.dumps(body).encode("utf-8")))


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


def organizations():
    """Organizations the user is an active member of, with whether they can create repositories."""
    result = []
    for membership in get_all("user/memberships/orgs?state=active"):
        login = membership["organization"]["login"]
        details = get_or_none("orgs/{}".format(login)) or {}
        admin = membership.get("role") == "admin"
        result.append({
            "login": login,
            "role": membership.get("role"),
            "can_create_repositories": True if admin else details.get("members_can_create_repositories"),
            "plan": (details.get("plan") or {}).get("name"),
        })
    return result


def owner_kind(owner):
    """`User`, `Organization`, or None when no account has this name (it is free for a new one)."""
    found = get_or_none("users/{}".format(owner))
    return found.get("type") if found else None


def name_status(owner, name):
    """("free" | "taken" | "redirect", full name GitHub answered with)."""
    found = get_or_none("repos/{}/{}".format(owner, name))
    if found is None:
        return "free", None
    if found["full_name"].lower() == "{}/{}".format(owner, name).lower():
        return "taken", found["full_name"]
    # A renamed or moved repository still answers under its old name. The name can be used again,
    # but that ends the redirect for old links and clones.
    return "redirect", found["full_name"]


def inspect(owner=None, names=()):
    user = get("user")
    result = {
        "login": user["login"],
        "name": user.get("name"),
        "plan": (user.get("plan") or {}).get("name"),
        "organizations": organizations(),
    }
    if owner:
        kind = owner_kind(owner)
        result["owner"] = {"login": owner, "type": kind}
        if kind is None:
            result["owner"]["note"] = "no account has this name; an organization can be created at " + NEW_ORGANIZATION_URL
        result["names"] = {}
        for name in names:
            status, full_name = name_status(owner, name) if kind else ("free", None)
            result["names"][name] = {"status": status, "repository": full_name}
    return result


def read_readme(path, base_dir, name):
    if not path:
        raise ProjectError("{}: the plan names no readme file".format(name))
    path = os.path.join(base_dir, path)
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise ProjectError("{}: can't read the readme {}: {}".format(name, path, error))
    if not text.strip():
        raise ProjectError("{}: the readme {} is empty".format(name, path))
    return path, text.rstrip("\n") + "\n"


def validate(planned, base_dir="."):
    """The plan with defaults filled in and READMEs read; raises ProjectError on anything GitHub would refuse."""
    owner = planned.get("owner")
    if not owner or not isinstance(owner, str):
        raise ProjectError("the plan has no owner")
    repositories = planned.get("repositories")
    if not repositories:
        raise ProjectError("the plan has no repositories")
    clean, seen = [], set()
    for entry in repositories:
        name = entry.get("name", "")
        if not NAME.match(name) or name in (".", ".."):
            raise ProjectError("invalid repository name {!r}: use letters, digits, '.', '-' and '_'".format(name))
        if name.lower() in seen:
            raise ProjectError("repository {} is listed twice".format(name))
        seen.add(name.lower())
        visibility = entry.get("visibility", "private")
        if visibility not in VISIBILITIES:
            raise ProjectError("{}: visibility must be one of {}".format(name, ", ".join(VISIBILITIES)))
        description = entry.get("description", "")
        if len(description) > DESCRIPTION_LIMIT:
            raise ProjectError("{}: the description is longer than {} characters".format(name, DESCRIPTION_LIMIT))
        topics = list(entry.get("topics", []))
        for topic in topics:
            if not TOPIC.match(topic):
                raise ProjectError("{}: invalid topic {!r}: lowercase letters, digits and '-', at most 50".format(
                    name, topic))
        readme, text = read_readme(entry.get("readme"), base_dir, name)
        clean.append({"name": name, "description": description, "visibility": visibility, "topics": topics,
                      "readme": readme, "readme_text": text})
    return {"owner": owner, "repositories": clean}


def create_request(owner, owner_type, entry):
    """The POST that creates `entry`: on the user's own account or in an organization."""
    body = {"name": entry["name"], "description": entry["description"], "auto_init": False}
    if owner_type == "Organization":
        body["visibility"] = entry["visibility"]
        return {"method": "POST", "path": "orgs/{}/repos".format(owner), "body": body}
    body["private"] = entry["visibility"] != "public"
    return {"method": "POST", "path": "user/repos", "body": body}


def is_empty(owner, name):
    """True when the repository has no commits yet (no branches)."""
    return get("repos/{}/{}/branches?per_page=1".format(owner, name)) == []


def readme_request(full_name, text):
    return {"method": "PUT", "path": "repos/{}/contents/README.md".format(full_name),
            "body": {"message": README_MESSAGE, "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}}


def plan(planned, base_dir="."):
    planned = validate(planned, base_dir)
    owner = planned["owner"]
    login = get("user")["login"]
    kind = owner_kind(owner)
    if kind is None:
        raise ProjectError("no account or organization is named {}; the user creates the organization at {} "
                           "and the plan is checked again".format(owner, NEW_ORGANIZATION_URL))
    if kind == "User" and owner.lower() != login.lower():
        raise ProjectError("{} is another user's account; repositories can be created only on {} or in an "
                           "organization".format(owner, login))
    warnings = []
    if kind == "Organization":
        membership = next((org for org in organizations() if org["login"].lower() == owner.lower()), None)
        if membership is None:
            raise ProjectError("{} is not a member of the organization {}".format(login, owner))
        if membership["can_create_repositories"] is False:
            raise ProjectError("members of {} can't create repositories and {} is not an owner".format(owner, login))
    steps = []
    for entry in planned["repositories"]:
        if entry["visibility"] == "internal" and kind != "Organization":
            raise ProjectError("{}: internal visibility exists only in organizations of an enterprise".format(
                entry["name"]))
        status, full_name = name_status(owner, entry["name"])
        step = {"name": entry["name"], "visibility": entry["visibility"], "topics": entry["topics"],
                "readme": entry["readme"]}
        if status == "taken" and is_empty(owner, entry["name"]):
            # Left empty by an interrupted apply, or created by hand: only the README is added.
            step["action"] = "readme"
            step["readme_request"] = readme_request(full_name, entry["readme_text"])
            warnings.append("{} already exists and is empty; only its README is added".format(full_name))
        elif status == "taken":
            step["action"] = "exists"
            warnings.append("{} already exists with commits and is left as it is".format(full_name))
        else:
            step["action"] = "create"
            step["request"] = create_request(owner, kind, entry)
            step["readme_request"] = readme_request("{}/{}".format(owner, entry["name"]), entry["readme_text"])
            if status == "redirect":
                warnings.append("{}/{} now redirects to {}; creating it ends that redirect".format(
                    owner, entry["name"], full_name))
        if entry["visibility"] == "public":
            warnings.append("{} will be public".format(entry["name"]))
        steps.append(step)
    return {"owner": owner, "owner_type": kind, "login": login, "repositories": steps, "warnings": warnings}


def apply(planned, base_dir="."):
    result = plan(planned, base_dir)
    created = []
    statuses = {"create": "created", "readme": "readme added", "exists": "left as it was"}
    for step in result["repositories"]:
        if step["action"] == "create":
            request = step["request"]
            repository = send(request["method"], request["path"], request["body"])
            if step["topics"]:
                send("PUT", "repos/{}/topics".format(repository["full_name"]), {"names": step["topics"]})
        else:
            repository = get("repos/{}/{}".format(result["owner"], step["name"]))
        if step["action"] in ("create", "readme"):
            request = step["readme_request"]
            send(request["method"], request["path"], request["body"])
        created.append({
            "name": step["name"],
            "status": statuses[step["action"]],
            "full_name": repository["full_name"],
            "visibility": repository.get("visibility"),
            "html_url": repository["html_url"],
            "ssh_url": repository["ssh_url"],
            "clone_url": repository["clone_url"],
        })
    return {"owner": result["owner"], "repositories": created}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    inspecting = commands.add_parser("inspect")
    inspecting.add_argument("--owner", help="user or organization to check")
    inspecting.add_argument("--name", action="append", default=[], help="repository name to check, repeatable")
    for command in ("plan", "apply"):
        commands.add_parser(command).add_argument("--file", required=True, help="plan file")
    args = parser.parse_args(argv)

    try:
        if args.command == "inspect":
            result = inspect(args.owner, args.name)
        else:
            with open(args.file, encoding="utf-8") as handle:
                planned = json.load(handle)
            base_dir = os.path.dirname(os.path.abspath(args.file))
            result = plan(planned, base_dir) if args.command == "plan" else apply(planned, base_dir)
    except (ProjectError, OSError, ValueError, KeyError) as error:
        print("error: {}".format(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
