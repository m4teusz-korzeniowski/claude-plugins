"""Tests for plugins/gitlab-to-github/scripts/compare_repo.py, without network or real repositories."""
import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugins", "gitlab-to-github", "scripts"))

import compare_repo  # noqa: E402

A, B, C, T, P = ("a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40)
SOURCE_URL = "git@gitlab.com:group/repo.git"
ME = "me@example.com"

SOURCE = "\n".join([
    "ref: refs/heads/main\tHEAD",
    A + "\tHEAD",
    A + "\trefs/heads/main",
    B + "\trefs/heads/feature/x",
    T + "\trefs/tags/v1",
    P + "\trefs/tags/v1^{}",
    C + "\trefs/merge-requests/1/head",
])


def raw_commit(email, signed):
    lines = [b"tree " + b"f" * 40, b"author A <" + email.encode() + b"> 1 +0000",
             b"committer A <" + email.encode() + b"> 1 +0000"]
    if signed:
        lines += [b"gpgsig -----BEGIN SSH SIGNATURE-----", b" abc", b" -----END SSH SIGNATURE-----"]
    return b"\n".join(lines) + b"\n\nsubject\n\nbody with committer <x@y> text\n"


class ParseLsRemoteTest(unittest.TestCase):
    def test_keeps_branches_and_tags_with_peeled_entries(self):
        refs, head = compare_repo.parse_ls_remote(SOURCE)
        self.assertEqual(head, "main")
        self.assertEqual(refs, {"refs/heads/main": A, "refs/heads/feature/x": B,
                                "refs/tags/v1": T, "refs/tags/v1^{}": P})

    def test_empty_repository_has_no_head(self):
        self.assertEqual(compare_repo.parse_ls_remote(""), ({}, None))


class DiffRefsTest(unittest.TestCase):
    def test_reports_missing_different_and_extra(self):
        source = {"refs/heads/main": A, "refs/heads/develop": B, "refs/tags/v1": T}
        target = {"refs/heads/main": A, "refs/heads/develop": C, "refs/heads/stray": C}
        self.assertEqual(compare_repo.diff_refs(source, target),
                         (["refs/tags/v1"], ["refs/heads/develop"], ["refs/heads/stray"]))

    def test_ignores_branches_opened_by_the_migration(self):
        target = {"refs/heads/main": A, "refs/heads/move-to-github": C}
        self.assertEqual(compare_repo.diff_refs({"refs/heads/main": A}, target, ["move-to-github"]),
                         ([], [], []))


class CommitHeadsTest(unittest.TestCase):
    def test_branches_then_peeled_tag_commits(self):
        refs, _ = compare_repo.parse_ls_remote(SOURCE + "\n" + C + "\trefs/tags/light")
        self.assertEqual(compare_repo.commit_heads(refs, refs), [
            ("refs/heads/feature/x", B), ("refs/heads/main", A),
            ("refs/tags/light", C), ("refs/tags/v1", P)])

    def test_skips_refs_that_differ_on_the_target(self):
        refs, _ = compare_repo.parse_ls_remote(SOURCE)
        self.assertEqual(compare_repo.commit_heads(refs, {"refs/heads/main": A}), [("refs/heads/main", A)])


class CommitInfoTest(unittest.TestCase):
    def test_signed_commit_with_committer_email(self):
        self.assertEqual(compare_repo.commit_info(raw_commit("Me@Example.com", True)), (True, ME))

    def test_unsigned_commit(self):
        self.assertEqual(compare_repo.commit_info(raw_commit(ME, False)), (False, ME))

    def test_sha256_signature_header(self):
        raw = raw_commit(ME, False).replace(b"\n\n", b"\ngpgsig-sha256 x\n\n", 1)
        self.assertEqual(compare_repo.commit_info(raw), (True, ME))

    def test_signature_text_in_the_message_does_not_count(self):
        raw = raw_commit(ME, False) + b"gpgsig fake\n"
        self.assertEqual(compare_repo.commit_info(raw), (False, ME))


class ParseBatchTest(unittest.TestCase):
    def test_reads_commits_and_skips_missing_and_other_objects(self):
        first, second = raw_commit(ME, True), b"blob content\n\n"
        data = (A.encode() + b" commit %d\n" % len(first) + first + b"\n"
                + B.encode() + b" missing\n"
                + C.encode() + b" blob %d\n" % len(second) + second + b"\n")
        self.assertEqual(compare_repo.parse_batch(data), {A: first})


class ParseVerificationTest(unittest.TestCase):
    def test_tsv_lines(self):
        text = "{}\ttrue\tvalid\n{}\tfalse\tunsigned\n{}\tfalse\n".format(A, B, C)
        self.assertEqual(compare_repo.parse_verification(text),
                         {A: (True, "valid"), B: (False, "unsigned"), C: (False, "")})


class ClassifyTest(unittest.TestCase):
    def test_verdicts(self):
        own = {ME}
        self.assertEqual(compare_repo.classify(True, ME, True, "valid", own), "verified")
        self.assertEqual(compare_repo.classify(False, ME, False, "unsigned", own), "unsigned")
        self.assertEqual(compare_repo.classify(True, ME, False, "unknown_key", own), "not-verified:unknown_key")
        self.assertEqual(compare_repo.classify(True, "other@example.com", False, "unknown_key", own),
                         "foreign-not-verified:unknown_key")


class SummarizeTest(unittest.TestCase):
    def test_problems_and_warnings(self):
        counts, problems, warnings = compare_repo.summarize({
            A: "verified", B: "unsigned", C: "not-verified:unverified_email",
            T: "foreign-not-verified:unknown_key", P: "missing-on-target"})
        self.assertEqual(counts, {"verified": 1, "unsigned": 1, "not-verified": 1,
                                  "foreign-not-verified": 1, "missing-on-target": 1})
        self.assertEqual(problems, [(C, "not-verified:unverified_email"), (P, "missing-on-target")])
        self.assertEqual(warnings, [(T, "foreign-not-verified:unknown_key")])


class GithubVerificationTest(unittest.TestCase):
    def test_looks_up_only_unchecked_commits(self):
        history = {A: [A, B], C: [C, A, B]}
        calls = []

        def fake_rev_list(repo, include, exclude=()):
            excluded = {sha for head in exclude for sha in history[head]}
            return [sha for sha in history[include[0]] if sha not in excluded]

        def fake_run(args, cwd=None, stdin=None):
            calls.append(args[2])
            sha = args[2].rsplit("/", 1)[1]
            return "{}\ttrue\tvalid\n".format(sha)

        with mock.patch.object(compare_repo, "rev_list", side_effect=fake_rev_list), \
                mock.patch.object(compare_repo, "run", side_effect=fake_run):
            seen = compare_repo.github_verification("/repo", "org/repo", [("refs/heads/main", A),
                                                                          ("refs/heads/feature/x", C)])
        self.assertEqual(set(seen), {A, B, C})
        self.assertEqual(sorted(calls), ["repos/org/repo/commits/" + sha for sha in (A, B, C)])

    def test_pages_long_histories_until_covered(self):
        shas = ["{:040x}".format(number) for number in range(150)]
        pages = []

        def fake_run(args, cwd=None, stdin=None):
            page = int(args[2].rsplit("page=", 1)[1])
            pages.append(page)
            return "".join("{}\tfalse\tunsigned\n".format(sha) for sha in shas[(page - 1) * 100:page * 100])

        with mock.patch.object(compare_repo, "rev_list", return_value=shas), \
                mock.patch.object(compare_repo, "run", side_effect=fake_run):
            seen = compare_repo.github_verification("/repo", "org/repo", [("refs/heads/main", shas[0])])
        self.assertEqual(len(seen), 150)
        self.assertEqual(pages, [1, 2])


class CompareTest(unittest.TestCase):
    def compare(self, target_ls_remote, local, remote, ignored=()):
        def fake_run(args, cwd=None, stdin=None):
            return SOURCE if SOURCE_URL in args else target_ls_remote

        with mock.patch.object(compare_repo, "run", side_effect=fake_run), \
                mock.patch.object(compare_repo, "local_commits", return_value=local), \
                mock.patch.object(compare_repo, "github_verification", return_value=remote):
            return compare_repo.compare("/repo", SOURCE_URL, "org/repo", ignored_branches=ignored,
                                        own_emails=[ME])

    def test_identical_repository_passes(self):
        result = self.compare(SOURCE, {A: (True, ME), B: (False, ME)},
                              {A: (True, "valid"), B: (False, "unsigned")})
        self.assertTrue(result["ok"])
        self.assertEqual((result["branches"], result["tags"]), (2, 1))
        self.assertEqual(result["signatures"], {"verified": 1, "unsigned": 1})
        self.assertIn("Result: PASS", compare_repo.render(result))

    def test_own_unverified_signature_fails(self):
        result = self.compare(SOURCE, {A: (True, ME)}, {A: (False, "unknown_key")})
        self.assertFalse(result["ok"])
        self.assertIn("FAIL aaaaaaaaaaaa not-verified:unknown_key", compare_repo.render(result))

    def test_foreign_unverified_signature_only_warns(self):
        result = self.compare(SOURCE, {A: (True, "other@example.com")}, {A: (False, "unknown_key")})
        self.assertTrue(result["ok"])
        self.assertIn("WARN", compare_repo.render(result))

    def test_other_default_branch_fails(self):
        target = SOURCE.replace("ref: refs/heads/main\tHEAD", "ref: refs/heads/feature/x\tHEAD")
        result = self.compare(target, {A: (True, ME)}, {A: (True, "valid")})
        self.assertFalse(result["ok"])
        self.assertEqual(result["default_branch"], {"source": "main", "target": "feature/x"})

    def test_missing_tag_fails_and_is_shown_once(self):
        target = "\n".join(line for line in SOURCE.splitlines() if "refs/tags/" not in line)
        result = self.compare(target, {A: (True, ME)}, {A: (True, "valid")})
        self.assertFalse(result["ok"])
        self.assertEqual(result["missing"], ["refs/tags/v1", "refs/tags/v1^{}"])
        self.assertEqual(compare_repo.render(result).count("missing on target"), 1)

    def test_branch_opened_by_the_migration_is_ignored(self):
        target = SOURCE + "\n" + C + "\trefs/heads/move-to-github"
        self.assertFalse(self.compare(target, {}, {})["ok"])
        self.assertTrue(self.compare(target, {}, {}, ignored=["move-to-github"])["ok"])

    def test_empty_target_fails(self):
        result = self.compare("", {}, {})
        self.assertFalse(result["ok"])
        self.assertEqual(result["default_branch"]["target"], None)


class MainTest(unittest.TestCase):
    def main(self, result=None, error=None):
        compare = mock.patch.object(compare_repo, "compare",
                                    side_effect=error, return_value=result)
        with compare, redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            return compare_repo.main(["--repo", ".", "--source", SOURCE_URL, "--target", "o/r",
                                      "--email", ME])

    def test_exit_codes(self):
        base = {"target": "o/r", "branches": 0, "tags": 0, "missing": [], "different": [], "extra": [],
                "default_branch": {"source": None, "target": None}, "signatures": {},
                "signature_problems": [], "signature_warnings": []}
        self.assertEqual(self.main(dict(base, ok=True)), 0)
        self.assertEqual(self.main(dict(base, ok=False)), 1)
        self.assertEqual(self.main(error=compare_repo.CompareError("boom")), 2)


if __name__ == "__main__":
    unittest.main()
