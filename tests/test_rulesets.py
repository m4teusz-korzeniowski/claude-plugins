"""Tests for plugins/github/scripts/rulesets.py, without network: `gh` calls are replaced."""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugins", "github", "scripts"))

import rulesets  # noqa: E402

REPO = "owner/repo"
ACTIONS = 15368
EXISTING = {
    "id": 7, "name": "protected-branches", "source_type": "Repository", "enforcement": "active",
    "include": ["refs/heads/main"], "exclude": ["refs/heads/main-old"],
    "rules": [{"type": "deletion"}, {"type": "required_linear_history"},
              {"type": "required_status_checks", "parameters": {
                  "strict_required_status_checks_policy": True,
                  "required_status_checks": [{"context": "lint", "integration_id": ACTIONS}]}}],
    "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
}
CHECKS = [{"name": "test (oldest)", "app_id": ACTIONS, "app": "github-actions", "conclusion": "success",
           "pull_request": 3},
          {"name": "ci/legacy", "app_id": None, "app": None, "conclusion": "success", "pull_request": 3}]


def rule(body, rule_type):
    return next(item for item in body["rules"] if item["type"] == rule_type)


class RefPatternTest(unittest.TestCase):
    def test_names_become_branch_refs(self):
        self.assertEqual(rulesets.ref_pattern("main"), "refs/heads/main")
        self.assertEqual(rulesets.ref_pattern("release/**"), "refs/heads/release/**")

    def test_special_values_and_full_refs_stay(self):
        for value in ("~DEFAULT_BRANCH", "~ALL", "refs/heads/develop"):
            self.assertEqual(rulesets.ref_pattern(value), value)


class SuggestBranchesTest(unittest.TestCase):
    def test_default_covered_and_common_branches_once_each(self):
        branches = ["main", "develop", "feature/x", "release/1.0", "release/2.0"]
        covered = [{"include": ["refs/heads/main", "~DEFAULT_BRANCH"]}]
        self.assertEqual(rulesets.suggest_branches("main", branches, covered),
                         ["main", "~DEFAULT_BRANCH", "develop", "release/**"])


class ChooseRulesetTest(unittest.TestCase):
    def test_picks_the_named_repository_ruleset(self):
        organization = dict(EXISTING, id=8, source_type="Organization")
        self.assertEqual(rulesets.choose_ruleset([organization, EXISTING], "protected-branches"), EXISTING)
        self.assertIsNone(rulesets.choose_ruleset([organization], "protected-branches"))

    def test_by_id_refuses_an_organization_ruleset(self):
        organization = dict(EXISTING, id=8, source_type="Organization")
        with self.assertRaisesRegex(rulesets.RulesetError, "organization"):
            rulesets.choose_ruleset([organization], "x", 8)
        with self.assertRaisesRegex(rulesets.RulesetError, "no branch ruleset"):
            rulesets.choose_ruleset([EXISTING], "x", 99)


class ResolveChecksTest(unittest.TestCase):
    def test_binds_checks_to_the_reporting_app(self):
        self.assertEqual(rulesets.resolve_checks(["test (oldest)", "ci/legacy"], CHECKS),
                         [{"context": "test (oldest)", "integration_id": ACTIONS}, {"context": "ci/legacy"}])

    def test_refuses_a_check_that_never_ran(self):
        with self.assertRaisesRegex(rulesets.RulesetError, "block every merge: build"):
            rulesets.resolve_checks(["build"], CHECKS)

    def test_accepts_a_check_the_ruleset_already_requires(self):
        self.assertEqual(rulesets.resolve_checks(["lint"], [], ["lint"]), [{"context": "lint"}])


class MergeRulesetTest(unittest.TestCase):
    def test_new_ruleset_has_the_baseline(self):
        body, changes, warnings = rulesets.merge_ruleset(None, "protected-branches", ["main", "release/**"])
        self.assertEqual(body["conditions"]["ref_name"],
                         {"include": ["refs/heads/main", "refs/heads/release/**"], "exclude": []})
        self.assertEqual([item["type"] for item in body["rules"]], ["deletion", "non_fast_forward", "pull_request"])
        self.assertEqual(rule(body, "pull_request")["parameters"]["required_approving_review_count"], 0)
        self.assertEqual((body["enforcement"], body["bypass_actors"]), ("active", []))
        self.assertNotIn("update", [item["type"] for item in body["rules"]])
        self.assertEqual(warnings, [])
        self.assertIn("protect refs/heads/release/**", changes)

    def test_existing_ruleset_only_gains(self):
        checks = [{"context": "test (oldest)", "integration_id": ACTIONS}]
        body, changes, warnings = rulesets.merge_ruleset(EXISTING, "ignored", ["main", "develop"], checks, True)
        self.assertEqual(body["name"], "protected-branches")
        self.assertEqual(body["conditions"]["ref_name"]["include"], ["refs/heads/main", "refs/heads/develop"])
        self.assertEqual(body["conditions"]["ref_name"]["exclude"], ["refs/heads/main-old"])
        self.assertEqual(body["bypass_actors"], EXISTING["bypass_actors"])
        self.assertIn({"type": "required_linear_history"}, body["rules"])
        status = rule(body, "required_status_checks")["parameters"]
        self.assertTrue(status["strict_required_status_checks_policy"])
        self.assertEqual([entry["context"] for entry in status["required_status_checks"]], ["lint", "test (oldest)"])
        self.assertEqual(changes, ["protect refs/heads/develop", "add rule non_fast_forward", "add rule pull_request",
                                   "require check test (oldest)", "add rule required_signatures"])
        self.assertEqual(len(warnings), 1)
        self.assertIn("bypass", warnings[0])
        self.assertEqual(len(EXISTING["rules"]), 3, "the existing ruleset is not modified in place")

    def test_running_twice_changes_nothing(self):
        first, _, _ = rulesets.merge_ruleset(None, "p", ["main"], [{"context": "c"}], True)
        again = dict(first, id=1, include=first["conditions"]["ref_name"]["include"], exclude=[])
        second, changes, _ = rulesets.merge_ruleset(again, "p", ["main"], [{"context": "c"}], True)
        self.assertEqual(changes, [])
        self.assertEqual(second["rules"], first["rules"])

    def test_warns_about_rules_that_block_merging(self):
        existing = dict(EXISTING, enforcement="disabled", bypass_actors=[], rules=[
            {"type": "update"},
            {"type": "pull_request", "parameters": {"required_approving_review_count": 1}}])
        _, _, warnings = rulesets.merge_ruleset(existing, "p", ["main"])
        self.assertEqual(len(warnings), 3)
        self.assertIn("`update`", warnings[0])
        self.assertIn("1 approval", warnings[1])
        self.assertIn("disabled", warnings[2])


class FakeGitHub:
    """Answers `gh api` GET paths from a dict and records writes."""

    def __init__(self, responses):
        self.responses, self.writes = responses, []

    def __call__(self, args, stdin=None):
        if "-X" in args:
            self.writes.append((args[2], args[3], json.loads(stdin.decode())))
            return json.dumps(dict(json.loads(stdin.decode()), id=7, source_type="Repository"))
        return json.dumps(self.responses[args[1]])


GITHUB = {
    "repos/owner/repo/rulesets?targets=branch&per_page=100&page=1": [{"id": 7}],
    "repos/owner/repo/rulesets/7": dict(
        {key: value for key, value in EXISTING.items() if key not in ("include", "exclude")},
        conditions={"ref_name": {"include": ["refs/heads/main"], "exclude": []}}),
    "repos/owner/repo/pulls?state=all&sort=updated&direction=desc&per_page=5": [
        {"number": 3, "head": {"sha": "a" * 40}}],
    "repos/owner/repo/commits/{}/check-runs?per_page=100".format("a" * 40): {"check_runs": [
        {"name": "test (oldest)", "conclusion": "success", "app": {"id": ACTIONS, "slug": "github-actions"}}]},
    "repos/owner/repo/commits/{}/status".format("a" * 40): {"statuses": []},
}


class PlanAndApplyTest(unittest.TestCase):
    def test_plan_updates_the_named_ruleset_and_apply_puts_it(self):
        fake = FakeGitHub(GITHUB)
        with mock.patch.object(rulesets, "gh", side_effect=fake):
            planned = rulesets.plan(REPO, ["main"], ["test (oldest)"])
            stored = rulesets.apply(REPO, planned)
        self.assertEqual(planned["ruleset_id"], 7)
        self.assertIn("require check test (oldest)", planned["changes"])
        method, path, sent = fake.writes[0]
        self.assertEqual((method, path), ("PUT", "repos/owner/repo/rulesets/7"))
        self.assertEqual(sorted(sent), sorted(rulesets.BODY_FIELDS))
        self.assertEqual(stored["id"], 7)

    def test_apply_creates_a_new_ruleset_with_post(self):
        fake = FakeGitHub({})
        body, _, _ = rulesets.merge_ruleset(None, "protected-branches", ["main"])
        with mock.patch.object(rulesets, "gh", side_effect=fake):
            rulesets.apply(REPO, {"repository": REPO, "ruleset_id": None, "body": body})
        self.assertEqual(fake.writes[0][:2], ("POST", "repos/owner/repo/rulesets"))

    def test_apply_refuses_a_plan_for_another_repository(self):
        with self.assertRaisesRegex(rulesets.RulesetError, "other/repo"):
            rulesets.apply(REPO, {"repository": "other/repo", "ruleset_id": None, "body": {}})

    def test_plan_needs_a_branch(self):
        with self.assertRaisesRegex(rulesets.RulesetError, "at least one branch"):
            rulesets.plan(REPO, [])


class GetAllTest(unittest.TestCase):
    def test_reads_pages_until_a_short_one(self):
        pages = {1: [{"name": str(i)} for i in range(100)], 2: [{"name": "last"}]}

        def fake_get(path):
            return pages[int(path.rsplit("page=", 1)[1])]

        with mock.patch.object(rulesets, "get", side_effect=fake_get):
            self.assertEqual(len(rulesets.get_all("repos/owner/repo/branches")), 101)


if __name__ == "__main__":
    unittest.main()
