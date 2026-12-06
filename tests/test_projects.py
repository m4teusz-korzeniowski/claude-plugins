"""Tests for plugins/github/scripts/projects.py, without network: `gh` calls are replaced."""
import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugins", "github", "scripts"))

import projects  # noqa: E402

LOGIN = "me"


def repository(full_name):
    return {"full_name": full_name, "visibility": "private", "html_url": "https://github.com/" + full_name,
            "ssh_url": "git@github.com:{}.git".format(full_name),
            "clone_url": "https://github.com/{}.git".format(full_name)}


class FakeGitHub:
    """Answers `gh api` GET paths from a dict (missing paths are 404) and records writes."""

    def __init__(self, responses):
        self.responses, self.writes = dict(responses), []

    def __call__(self, args, stdin=None):
        if "-X" in args:
            method, path, body = args[2], args[3], json.loads(stdin.decode())
            self.writes.append((method, path, body))
            if method == "PUT":
                return json.dumps({})
            owner = path.split("/")[1] if path.startswith("orgs/") else LOGIN
            return json.dumps(repository("{}/{}".format(owner, body["name"])))
        path = args[1]
        if path not in self.responses:
            raise projects.NotFound("gh: Not Found (HTTP 404)")
        return json.dumps(self.responses[path])


GITHUB = {
    "user": {"login": LOGIN, "name": "Me Myself", "plan": {"name": "free"}},
    "user/memberships/orgs?state=active&per_page=100&page=1": [
        {"organization": {"login": "team"}, "role": "member"},
        {"organization": {"login": "mine"}, "role": "admin"}],
    "orgs/team": {"members_can_create_repositories": False, "plan": None},
    "orgs/mine": {"members_can_create_repositories": False, "plan": {"name": "free"}},
    "users/me": {"type": "User"},
    "users/team": {"type": "Organization"},
    "users/mine": {"type": "Organization"},
    "users/someone": {"type": "User"},
    "repos/mine/api": repository("mine/api"),
    "repos/mine/api/branches?per_page=1": [{"name": "main"}],
    "repos/mine/empty": repository("mine/empty"),
    "repos/mine/empty/branches?per_page=1": [],
    "repos/mine/old-name": repository("mine/new-name"),
}


def run(function, *args):
    fake = FakeGitHub(GITHUB)
    with mock.patch.object(projects, "gh", side_effect=fake):
        return function(*args), fake


class PlanDirectory(unittest.TestCase):
    """A temporary directory with a README for each repository name used in the tests."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = temporary.name
        for name in ("app", "site", "api", "web", "old-name", "empty", "x"):
            with open(os.path.join(self.directory, name + ".md"), "w", encoding="utf-8") as handle:
                handle.write("# {}\n\nŻółw.\n\n".format(name))

    def planned(self, owner, *repositories):
        return {"owner": owner, "repositories": [dict({"readme": entry["name"] + ".md"}, **entry)
                                                 for entry in repositories]}


class InspectTest(unittest.TestCase):
    def test_organizations_say_where_repositories_can_be_created(self):
        result, _ = run(projects.inspect)
        self.assertEqual(result["organizations"], [
            {"login": "team", "role": "member", "can_create_repositories": False, "plan": None},
            {"login": "mine", "role": "admin", "can_create_repositories": True, "plan": "free"}])
        self.assertEqual((result["login"], result["plan"]), (LOGIN, "free"))

    def test_names_are_free_taken_or_redirects(self):
        result, _ = run(projects.inspect, "mine", ["api", "web", "old-name"])
        self.assertEqual(result["owner"], {"login": "mine", "type": "Organization"})
        self.assertEqual({name: entry["status"] for name, entry in result["names"].items()},
                         {"api": "taken", "web": "free", "old-name": "redirect"})
        self.assertEqual(result["names"]["old-name"]["repository"], "mine/new-name")

    def test_an_unused_owner_name_can_become_an_organization(self):
        result, _ = run(projects.inspect, "fresh", ["api"])
        self.assertIsNone(result["owner"]["type"])
        self.assertIn(projects.NEW_ORGANIZATION_URL, result["owner"]["note"])
        self.assertEqual(result["names"]["api"]["status"], "free")


class ValidateTest(PlanDirectory):
    def test_defaults_to_private_and_reads_the_readme(self):
        planned = projects.validate(self.planned("me", {"name": "app"}), self.directory)
        entry = planned["repositories"][0]
        self.assertEqual((entry["visibility"], entry["description"], entry["topics"]), ("private", "", []))
        self.assertEqual(entry["readme"], os.path.join(self.directory, "app.md"))
        self.assertEqual(entry["readme_text"], "# app\n\nŻółw.\n")

    def test_refuses_what_github_would(self):
        cases = [
            ({"repositories": [{"name": "a"}]}, "no owner"),
            ({"owner": "me", "repositories": []}, "no repositories"),
            (self.planned("me", {"name": "a b"}), "invalid repository name"),
            (self.planned("me", {"name": ".."}), "invalid repository name"),
            (self.planned("me", {"name": "App", "readme": "app.md"}, {"name": "app"}), "twice"),
            (self.planned("me", {"name": "app", "visibility": "secret"}), "visibility"),
            (self.planned("me", {"name": "app", "description": "x" * 351}), "description"),
            (self.planned("me", {"name": "app", "topics": ["Upper"]}), "invalid topic"),
        ]
        for planned, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(projects.ProjectError, message):
                    projects.validate(planned, self.directory)

    def test_every_repository_needs_a_readable_readme(self):
        with open(os.path.join(self.directory, "blank.md"), "w", encoding="utf-8") as handle:
            handle.write("\n  \n")
        cases = [({"name": "app", "readme": ""}, "no readme"), ({"name": "app", "readme": "gone.md"}, "can't read"),
                 ({"name": "app", "readme": "blank.md"}, "empty")]
        for entry, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(projects.ProjectError, message):
                    projects.validate({"owner": "me", "repositories": [entry]}, self.directory)


class PlanTest(PlanDirectory):
    def test_personal_account_uses_user_repos_and_private_flag(self):
        result, fake = run(projects.plan, self.planned("me", {"name": "app", "description": "An app"},
                                                       {"name": "site", "visibility": "public"}), self.directory)
        app = result["repositories"][0]
        self.assertEqual(app["request"], {
            "method": "POST", "path": "user/repos",
            "body": {"name": "app", "description": "An app", "auto_init": False, "private": True}})
        self.assertEqual(app["readme_request"]["path"], "repos/me/app/contents/README.md")
        self.assertEqual(app["readme_request"]["body"]["message"], "Add README")
        self.assertEqual(base64.b64decode(app["readme_request"]["body"]["content"]).decode("utf-8"),
                         "# app\n\nŻółw.\n")
        self.assertFalse(result["repositories"][1]["request"]["body"]["private"])
        self.assertEqual(result["warnings"], ["site will be public"])
        self.assertEqual(fake.writes, [])

    def test_organization_existing_empty_and_redirected_names(self):
        result, _ = run(projects.plan, self.planned("mine", {"name": "api"}, {"name": "empty"}, {"name": "web"},
                                                    {"name": "old-name"}), self.directory)
        steps = result["repositories"]
        self.assertEqual([step["action"] for step in steps], ["exists", "readme", "create", "create"])
        self.assertNotIn("request", steps[0])
        self.assertNotIn("readme_request", steps[0])
        self.assertNotIn("request", steps[1])
        self.assertEqual(steps[1]["readme_request"]["path"], "repos/mine/empty/contents/README.md")
        self.assertEqual(steps[2]["request"]["path"], "orgs/mine/repos")
        self.assertEqual(steps[2]["request"]["body"]["visibility"], "private")
        self.assertEqual(len(result["warnings"]), 3)
        self.assertIn("with commits and is left as it is", result["warnings"][0])
        self.assertIn("only its README", result["warnings"][1])
        self.assertIn("redirect", result["warnings"][2])

    def test_refuses_owners_where_nothing_can_be_created(self):
        cases = [("fresh", "organizations/new"), ("someone", "another user's account"),
                 ("team", "can't create repositories")]
        for owner, message in cases:
            with self.subTest(owner=owner):
                with self.assertRaisesRegex(projects.ProjectError, message):
                    run(projects.plan, self.planned(owner, {"name": "x"}), self.directory)

    def test_internal_only_in_organizations(self):
        with self.assertRaisesRegex(projects.ProjectError, "internal"):
            run(projects.plan, self.planned("me", {"name": "x", "visibility": "internal"}), self.directory)


class ApplyTest(PlanDirectory):
    def test_creates_missing_repositories_with_readme_and_leaves_ones_with_commits_alone(self):
        result, fake = run(projects.apply, self.planned("mine", {"name": "api"}, {"name": "empty"},
                                                        {"name": "web", "topics": ["frontend"]}), self.directory)
        self.assertEqual([(method, path) for method, path, _ in fake.writes], [
            ("PUT", "repos/mine/empty/contents/README.md"),
            ("POST", "orgs/mine/repos"),
            ("PUT", "repos/mine/web/topics"),
            ("PUT", "repos/mine/web/contents/README.md")])
        self.assertEqual(fake.writes[2][2], {"names": ["frontend"]})
        self.assertEqual([(item["name"], item["status"]) for item in result["repositories"]],
                         [("api", "left as it was"), ("empty", "readme added"), ("web", "created")])
        self.assertEqual(result["repositories"][2]["ssh_url"], "git@github.com:mine/web.git")


class MainTest(PlanDirectory):
    def test_readme_paths_are_relative_to_the_plan_file(self):
        plan_file = os.path.join(self.directory, "plan.json")
        with open(plan_file, "w", encoding="utf-8") as handle:
            json.dump(self.planned("me", {"name": "app"}), handle)
        printed = io.StringIO()
        with mock.patch.object(projects, "gh", side_effect=FakeGitHub(GITHUB)), contextlib.redirect_stdout(printed):
            self.assertEqual(projects.main(["plan", "--file", plan_file]), 0)
        self.assertEqual(json.loads(printed.getvalue())["repositories"][0]["readme"], os.path.join(self.directory, "app.md"))


if __name__ == "__main__":
    unittest.main()
