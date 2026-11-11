"""Tests for the git-guard hook scripts. Run with: python -m unittest discover -s tests"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "git-guard", "scripts")
sys.path.insert(0, SCRIPTS)

import git_guard  # noqa: E402

# Attribution strings are assembled so that this file does not contain them literally.
TRAILER = "Co-Authored-By: " + "Claude Opus <noreply@" + "anthropic.com>"
GENERATED = "\U0001F916 Generated with [Claude Code](https://claude.com/" + "claude-code)"


def setUpModule():
    # Keep the user's global and system git config (signing, hooks) out of the test repositories.
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"


def run_git(cwd, *args):
    subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True)


def make_repo(branch="feature-x"):
    path = tempfile.mkdtemp(prefix="git-guard-test-")
    run_git(path, "init", "-q", "-b", "main")
    run_git(path, "config", "user.email", "test@example.com")
    run_git(path, "config", "user.name", "Test")
    run_git(path, "config", "commit.gpgsign", "false")
    with open(os.path.join(path, "README.md"), "w") as handle:
        handle.write("hello\n")
    run_git(path, "add", "README.md")
    run_git(path, "commit", "-q", "-m", "init")
    if branch != "main":
        run_git(path, "switch", "-q", "-c", branch)
    return path


def call(handler, data):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = handler(data)
    return code, stdout.getvalue(), stderr.getvalue()


class BashTestCase(unittest.TestCase):
    branch = "feature-x"

    def setUp(self):
        self.repo = make_repo(self.branch)
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)

    def bash(self, command, cwd=None):
        return call(git_guard.handle_bash, {"tool_input": {"command": command}, "cwd": cwd or self.repo})

    def assertBlocked(self, command, fragment, cwd=None):
        code, _, stderr = self.bash(command, cwd)
        self.assertEqual(code, 2, f"expected a block for: {command}")
        self.assertIn(fragment, stderr)

    def assertAllowed(self, command, cwd=None):
        code, stdout, stderr = self.bash(command, cwd)
        self.assertEqual(code, 0, f"unexpected block for {command}: {stderr}")
        self.assertEqual(stdout, "", f"unexpected decision for {command}: {stdout}")

    def assertAsks(self, command):
        code, stdout, _ = self.bash(command)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["hookSpecificOutput"]["permissionDecision"], "ask")


class AttributionTest(BashTestCase):
    def test_plain_commit_is_allowed(self):
        self.assertAllowed('git add README.md && git commit -m "docs: update readme"')

    def test_trailer_in_message_is_blocked(self):
        self.assertBlocked(f'git commit -m "docs: update" -m "{TRAILER}"', "AI attribution")

    def test_trailer_in_heredoc_message_is_blocked(self):
        command = f"git commit -m \"$(cat <<'EOF'\ndocs: update\n\n{TRAILER}\nEOF\n)\""
        self.assertBlocked(command, "AI attribution")

    def test_trailer_in_message_file_is_blocked(self):
        with open(os.path.join(self.repo, "msg.txt"), "w") as handle:
            handle.write(f"docs: update\n\n{TRAILER}\n")
        self.assertBlocked("git commit -F msg.txt", "AI attribution")

    def test_generated_line_in_glab_mr_is_blocked(self):
        self.assertBlocked(f'glab mr create --title "Add x" --description "Adds x.\n\n{GENERATED}"', "AI attribution")

    def test_clean_gh_pr_is_allowed(self):
        self.assertAllowed('gh pr create --title "Add x" --body "Adds x."')

    def test_mentioning_claude_code_is_allowed(self):
        self.assertAllowed('git commit -m "docs: describe the Claude Code plugin setup"')

    def test_reading_commands_are_not_checked(self):
        self.assertAllowed(f'git log --grep "{TRAILER}"')


class BypassTest(BashTestCase):
    def test_no_verify_is_blocked(self):
        self.assertBlocked('git commit --no-verify -m "x"', "skip git hooks")

    def test_short_no_verify_is_blocked(self):
        self.assertBlocked('git commit -nm "x"', "skip git hooks")

    def test_n_inside_message_is_not_a_flag(self):
        self.assertAllowed('git commit -m "-n is fine here"')

    def test_no_gpg_sign_is_blocked(self):
        self.assertBlocked('git commit --no-gpg-sign -m "x"', "skip signing")

    def test_signing_override_is_blocked(self):
        self.assertBlocked('git -c commit.gpgsign=false commit -m "x"', "protected git config")

    def test_harmless_override_is_allowed(self):
        self.assertAllowed("git -c color.ui=never status")

    def test_config_write_is_blocked(self):
        self.assertBlocked("git config --global commit.gpgsign false", "git config")
        self.assertBlocked("git config core.hooksPath /dev/null", "git config")
        self.assertBlocked("git config git-guard.protectedBranches none", "git config")

    def test_config_read_is_allowed(self):
        self.assertAllowed("git config --get user.email")
        self.assertAllowed("git config user.email")


class ProtectedBranchTest(BashTestCase):
    def test_push_task_branch_is_allowed(self):
        self.assertAllowed("git push -u origin feature-x")

    def test_push_to_main_is_blocked(self):
        self.assertBlocked("git push origin main", "protected branch `main`")

    def test_push_head_to_develop_is_blocked(self):
        self.assertBlocked("git push origin HEAD:develop", "protected branch `develop`")

    def test_push_to_release_branch_is_blocked(self):
        self.assertBlocked("git push origin feature-x:release/1.2", "protected branch `release/1.2`")

    def test_push_all_is_blocked(self):
        self.assertBlocked("git push --all origin", "all branches")

    def test_force_push_is_blocked(self):
        self.assertBlocked("git push --force origin feature-x", "Force pushes")
        self.assertBlocked("git push -uf origin feature-x", "Force pushes")
        self.assertBlocked("git push origin +feature-x", "Force pushes")

    def test_force_with_lease_on_task_branch_is_allowed(self):
        self.assertAllowed("git push --force-with-lease origin feature-x")

    def test_push_option_value_is_not_a_refspec(self):
        self.assertAllowed("git push -o merge_request.create -o merge_request.target=main origin feature-x")

    def test_redirections_are_ignored(self):
        self.assertAllowed("git push origin feature-x 2>&1 | tail -5")

    def test_cd_into_repository_is_followed(self):
        parent = os.path.dirname(self.repo)
        name = os.path.basename(self.repo)
        self.assertBlocked(f"cd {name} && git push origin main", "protected branch", cwd=parent)
        self.assertBlocked(f"git -C {name} push origin main", "protected branch", cwd=parent)

    def test_repository_can_configure_protected_branches(self):
        run_git(self.repo, "config", "git-guard.protectedBranches", "stable/*")
        self.assertAllowed("git push origin main")
        self.assertBlocked("git push origin stable/2", "protected branch")


class OnProtectedBranchTest(BashTestCase):
    branch = "main"

    def test_commit_on_main_is_blocked(self):
        self.assertBlocked('git commit -m "x"', "protected branch")

    def test_bare_push_on_main_is_blocked(self):
        self.assertBlocked("git push", "protected branch `main`")


class SecretTest(BashTestCase):
    def test_commit_with_private_key_is_blocked(self):
        with open(os.path.join(self.repo, "key.txt"), "w") as handle:
            handle.write("-----BEGIN OPENSSH " + "PRIVATE KEY-----\nabc\n")
        self.assertBlocked('git add key.txt && git commit -m "x"', "private key")

    def test_password_in_config_is_blocked_unless_allowed(self):
        path = os.path.join(self.repo, "application.yml")
        with open(path, "w") as handle:
            handle.write("password: hunter22\n")
        self.assertBlocked('git commit -am "x"', "hardcoded password")
        with open(path, "w") as handle:
            handle.write("password: hunter22  # secret-guard:allow\n")
        self.assertAllowed('git commit -am "x"')

    def test_placeholder_is_allowed(self):
        with open(os.path.join(self.repo, "application.yml"), "w") as handle:
            handle.write("password: ${DB_PASSWORD}\n")
        self.assertAllowed('git commit -am "x"')

    def test_push_with_committed_token_is_blocked(self):
        with open(os.path.join(self.repo, "ci.env.example"), "w") as handle:
            handle.write("TOKEN=glpat-" + "a" * 24 + "\n")
        run_git(self.repo, "add", ".")
        run_git(self.repo, "commit", "-q", "-m", "add token")
        self.assertBlocked("git push origin feature-x", "GitLab token")


class DestructiveTest(BashTestCase):
    def test_destructive_commands_ask(self):
        for command in ("git reset --hard HEAD~1", "git clean -fd", "git stash drop", "git branch -D old", "git checkout -- .", "git restore src"):
            with self.subTest(command=command):
                self.assertAsks(command)

    def test_safe_variants_do_not_ask(self):
        for command in ("git reset --soft HEAD~1", "git clean -n", "git stash push -m x", "git branch -d old", "git checkout -b new", "git restore --staged src"):
            with self.subTest(command=command):
                self.assertAllowed(command)


class McpTest(unittest.TestCase):
    def mcp(self, tool, tool_input):
        return call(git_guard.handle_mcp, {"tool_name": tool, "tool_input": tool_input})

    def test_clean_merge_request_is_allowed(self):
        code, stdout, _ = self.mcp("mcp__gitlab__save_merge_request", {"title": "Add x", "description": "Adds x."})
        self.assertEqual((code, stdout), (0, ""))

    def test_attribution_in_nested_text_is_blocked(self):
        code, _, stderr = self.mcp("mcp__x__save_note", {"body": {"text": f"Done.\n\n{GENERATED}"}})
        self.assertEqual(code, 2)
        self.assertIn("AI attribution", stderr)

    def test_api_commit_is_blocked(self):
        code, _, stderr = self.mcp("mcp__0030a0e4__add_commit", {"message": "x"})
        self.assertEqual(code, 2)
        self.assertIn("not signed", stderr)

    def test_merge_asks(self):
        code, stdout, _ = self.mcp("mcp__gitlab__accept_merge_request", {"iid": 1})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["hookSpecificOutput"]["permissionDecision"], "ask")


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo("claude/funny-name-1a2b3c")
        self.data_dir = tempfile.mkdtemp(prefix="git-guard-data-")
        os.environ["CLAUDE_PLUGIN_DATA"] = self.data_dir
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.data_dir, ignore_errors=True)
        self.addCleanup(os.environ.pop, "CLAUDE_PLUGIN_DATA", None)
        self.session = {"session_id": "abc", "cwd": self.repo}

    def stop(self, **extra):
        return call(git_guard.handle_stop, {**self.session, **extra})

    def test_session_start_gives_rules_and_branch_state(self):
        code, stdout, _ = call(git_guard.handle_session_start, self.session)
        self.assertEqual(code, 0)
        self.assertIn("No AI attribution anywhere", stdout)
        self.assertIn("agent-generated name", stdout)
        self.assertIn("base branch: main", stdout)

    def test_stop_reminds_once_about_uncommitted_changes(self):
        call(git_guard.handle_session_start, self.session)
        self.assertEqual(self.stop()[1], "")
        with open(os.path.join(self.repo, "new.txt"), "w") as handle:
            handle.write("x\n")
        output = json.loads(self.stop()[1])
        self.assertEqual(output["decision"], "block")
        self.assertIn("new.txt", output["reason"])
        self.assertEqual(self.stop()[1], "", "the same state must not be reported twice")

    def test_stop_ignores_the_users_own_changes(self):
        with open(os.path.join(self.repo, "README.md"), "a") as handle:
            handle.write("user edit\n")
        call(git_guard.handle_session_start, self.session)
        self.assertEqual(self.stop()[1], "")

    def test_stop_stays_quiet_when_waiting_for_the_user(self):
        call(git_guard.handle_session_start, self.session)
        with open(os.path.join(self.repo, "new.txt"), "w") as handle:
            handle.write("x\n")
        self.assertEqual(self.stop(last_assistant_message="Which option do you prefer?")[1], "")
        self.assertEqual(self.stop(stop_hook_active=True)[1], "")


@unittest.skipIf(shutil.which("sh") is None, "sh is not available")
class LauncherTest(unittest.TestCase):
    def test_hook_runs_through_the_launcher(self):
        repo = make_repo("main")
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        hook_input = json.dumps({"tool_input": {"command": "git push origin main"}, "cwd": repo})
        result = subprocess.run(
            ["sh", os.path.join(SCRIPTS, "run.sh"), "git_guard.py", "bash"],
            input=hook_input.encode(),
            capture_output=True,
        )
        self.assertEqual(result.returncode, 2, result.stderr.decode(errors="replace"))
        self.assertIn(b"protected branch", result.stderr)


if __name__ == "__main__":
    unittest.main()
