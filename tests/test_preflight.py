"""Tests for plugins/gitlab-to-github/scripts/preflight.py, without network or real repositories."""
import base64
import hashlib
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugins", "gitlab-to-github", "scripts"))

import preflight  # noqa: E402


def ssh_string(data):
    return len(data).to_bytes(4, "big") + data


KEY_BLOB = ssh_string(b"ssh-ed25519") + ssh_string(b"\x01" * 32)
KEY_LINE = "ssh-ed25519 " + base64.b64encode(KEY_BLOB).decode() + " me@host"
FINGERPRINT = "SHA256:" + base64.b64encode(hashlib.sha256(KEY_BLOB).digest()).decode().rstrip("=")


def ssh_signature(key_blob=KEY_BLOB):
    data = (b"SSHSIG" + (1).to_bytes(4, "big") + ssh_string(key_blob) + ssh_string(b"git")
            + ssh_string(b"") + ssh_string(b"sha512") + ssh_string(b"sig"))
    body = base64.b64encode(data).decode()
    return "\n".join(["-----BEGIN SSH SIGNATURE-----", body[:70], body[70:], "-----END SSH SIGNATURE-----"])


def signed_commit(signature):
    lines = signature.split("\n")
    header = "gpgsig " + lines[0] + "".join("\n " + line for line in lines[1:])
    return ("tree " + "f" * 40 + "\ncommitter Me <me@example.com> 1 +0000\n" + header
            + "\n\nsubject\n").encode()


class SignatureTest(unittest.TestCase):
    def test_signature_block_from_commit_header(self):
        signature = ssh_signature()
        self.assertEqual(preflight.signature_block(signed_commit(signature)), signature)

    def test_no_signature(self):
        self.assertIsNone(preflight.signature_block(b"tree x\ncommitter A <a@b> 1 +0000\n\nmsg\n"))

    def test_ssh_signature_fingerprint_matches_the_public_key(self):
        self.assertEqual(preflight.ssh_signature_fingerprint(ssh_signature()), FINGERPRINT)
        self.assertEqual(preflight.public_key_fingerprint(KEY_LINE), FINGERPRINT)

    def test_pgp_signature_has_no_ssh_fingerprint(self):
        pgp = "-----BEGIN PGP SIGNATURE-----\n\niQEz\n-----END PGP SIGNATURE-----"
        self.assertIsNone(preflight.ssh_signature_fingerprint(pgp))


class ScopesTest(unittest.TestCase):
    def test_parse_scopes(self):
        headers = "HTTP/2.0 200 OK\nX-Oauth-Scopes: repo, read:org, workflow\nX-Other: 1"
        self.assertEqual(preflight.parse_scopes(headers), {"repo", "read:org", "workflow"})
        self.assertIsNone(preflight.parse_scopes("HTTP/2.0 200 OK"))


def fake_calls(responses):
    """call() stand-in answering by the joined command line."""
    def call(args, cwd=None, timeout=60):
        key = " ".join(args)
        for prefix, response in responses.items():
            if key.startswith(prefix):
                return response
        return 1, "", "unexpected: " + key
    return call


ALL_SCOPES = ", ".join(preflight.GH_SCOPES + ("gist",))


class GithubTest(unittest.TestCase):
    def check(self, scopes, owner, membership=None):
        user = "HTTP/2.0 200 OK\nX-Oauth-Scopes: {}\n\n{}".format(scopes, json.dumps({"login": "me"}))
        responses = {"gh api -i user": (0, user, "")}
        if membership is not None:
            responses["gh api user/memberships/orgs/"] = membership
        report = preflight.Report()
        with mock.patch.object(preflight, "call", side_effect=fake_calls(responses)):
            login = preflight.check_github(report, owner)
        return login, report

    def test_all_scopes_and_own_account(self):
        login, report = self.check(ALL_SCOPES, "me")
        self.assertEqual(login, "me")
        self.assertFalse(report.failed)

    def test_delete_scope_fails(self):
        _, report = self.check(ALL_SCOPES + ", delete_repo", "me")
        self.assertTrue(report.failed)
        self.assertIn("-r delete_repo", report.render())

    def test_missing_scope_fails_with_refresh_command(self):
        _, report = self.check("repo, gist", "me")
        self.assertIn("gh auth refresh -h github.com -s workflow", report.render())

    def test_organization_needs_admin_role(self):
        admin = (0, json.dumps({"role": "admin", "state": "active"}), "")
        member = (0, json.dumps({"role": "member", "state": "active"}), "")
        self.assertFalse(self.check(ALL_SCOPES, "org", admin)[1].failed)
        self.assertTrue(self.check(ALL_SCOPES, "org", member)[1].failed)
        self.assertTrue(self.check(ALL_SCOPES, "org", (1, "", "404"))[1].failed)

    def test_not_logged_in(self):
        report = preflight.Report()
        with mock.patch.object(preflight, "call", return_value=(1, "", "not logged in")):
            self.assertIsNone(preflight.check_github(report, "me"))
        self.assertIn("gh auth login", report.render())


class GitlabTest(unittest.TestCase):
    def check(self, token_response):
        responses = {"glab api --hostname gitlab.com user": (0, "{}", ""),
                     "glab api --hostname gitlab.com personal_access_tokens/self": token_response}
        report = preflight.Report()
        with mock.patch.object(preflight, "call", side_effect=fake_calls(responses)):
            preflight.check_gitlab(report, "gitlab.com")
        return report

    def test_read_only_token_passes(self):
        self.assertFalse(self.check((0, json.dumps({"scopes": ["read_api", "read_repository"]}), "")).failed)

    def test_write_scope_fails(self):
        report = self.check((0, json.dumps({"scopes": ["api", "read_repository"]}), ""))
        self.assertTrue(report.failed)
        self.assertIn("can write: api", report.render())

    def test_oauth_login_cannot_be_confirmed_read_only(self):
        self.assertTrue(self.check((1, "", "404 Not Found")).failed)


class SshTest(unittest.TestCase):
    def check(self, response):
        report = preflight.Report()
        with mock.patch.object(preflight, "call", return_value=response):
            preflight.check_ssh(report)
        return report

    def test_greeting_passes_despite_exit_code_1(self):
        report = self.check((1, "", "Hi me! You've successfully authenticated, but GitHub does not provide shell access."))
        self.assertFalse(report.failed)

    def test_unknown_host_key_has_its_own_fix(self):
        report = self.check((255, "", "Host key verification failed."))
        self.assertIn("known_hosts", report.render())

    def test_permission_denied(self):
        self.assertTrue(self.check((255, "", "git@github.com: Permission denied (publickey).")).failed)


class SigningTest(unittest.TestCase):
    def test_keys_and_emails_against_github(self):
        other_blob = ssh_string(b"ssh-ed25519") + ssh_string(b"\x02" * 32)
        other = preflight.fingerprint(other_blob)
        responses = {
            "gh api --paginate user/ssh_signing_keys": (0, json.dumps([{"key": KEY_LINE}]), ""),
            "git config --get user.signingkey": (1, "", ""),
            "gh api --paginate user/emails": (0, json.dumps([{"email": "me@example.com", "verified": True}]), ""),
        }
        report = preflight.Report()
        with mock.patch.object(preflight, "user_signatures",
                               return_value=({FINGERPRINT: "repo", other: "repo"}, 0, {"me@example.com"})), \
                mock.patch.object(preflight, "call", side_effect=fake_calls(responses)):
            preflight.check_signing(report, ["/repo"], {"me@example.com"}, "gitlab.com", "me")
        statuses = {(entry["status"], entry["message"].split(" (")[0]) for entry in report.items}
        self.assertIn(("ok", "signing key " + FINGERPRINT), statuses)
        self.assertIn(("fail", "signing key " + other), statuses)
        self.assertIn(("ok", "email me@example.com is verified on GitHub"), statuses)


class LargeBlobsTest(unittest.TestCase):
    def test_only_blobs_over_the_warning_limit_largest_first(self):
        mb = 1024 * 1024
        text = "\n".join([
            "blob {} {} small.txt".format("a" * 40, 10),
            "blob {} {} big file.bin".format("b" * 40, 60 * mb),
            "tree {} {} dir".format("c" * 40, 200 * mb),
            "blob {} {} huge.iso".format("d" * 40, 150 * mb),
            "commit {} {}".format("e" * 40, 300),
        ])
        self.assertEqual(preflight.large_blobs(text), [(150 * mb, "huge.iso"), (60 * mb, "big file.bin")])


class SizesTest(unittest.TestCase):
    def check(self, batch_check):
        report = preflight.Report()
        with mock.patch.object(preflight, "source_heads", return_value=["a" * 40]), \
                mock.patch.object(preflight.compare_repo, "run", side_effect=["objects", batch_check.encode()]):
            preflight.check_sizes(report, ["/repo"], "gitlab.com")
        return report

    def test_file_over_100_mb_fails(self):
        report = self.check("blob {} {} huge.iso".format("d" * 40, 150 * 1024 * 1024))
        self.assertTrue(report.failed)
        self.assertIn("huge.iso (150 MB)", report.render())

    def test_file_over_50_mb_only_warns(self):
        report = self.check("blob {} {} big.bin".format("d" * 40, 60 * 1024 * 1024))
        self.assertFalse(report.failed)
        self.assertEqual(report.items[0]["status"], "warn")

    def test_small_files_pass(self):
        self.assertEqual(self.check("blob {} 10 a.txt".format("d" * 40)).items[0]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
