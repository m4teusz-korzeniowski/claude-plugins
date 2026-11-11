---
name: mr-feedback
description: Address the review comments on the current branch's merge request (GitLab) or pull request (GitHub) - apply the requested changes in new commits, push, and reply in each discussion. Use when the user says the MR or PR has comments or feedback, asks to address the review, or when the current branch's MR or PR has unresolved discussions. Also available as /git:mr-feedback [extra instructions].
argument-hint: "[extra instructions]"
---

Work through the open review discussions of the current branch's merge request (pull request on
GitHub). Work on your own, but leave the decision to the reviewer wherever you disagree. Talk to
the user in their language.

Extra instructions from the user (may be empty): $ARGUMENTS

## 1. Find the merge request and its discussions

Find the open merge request whose source branch is the current branch, with the host's MCP tools
or CLI (`glab mr view --comments` on GitLab, `gh pr view --comments` and
`gh api repos/{owner}/{repo}/pulls/{number}/comments` on GitHub). Collect the unresolved
discussions, including inline comments with their file and line. Skip resolved ones and plain
approvals. If there is nothing to address, say so and stop.

## 2. Decide per discussion

- **A clear request** (rename this, add a test, handle this case): apply it.
- **A question**: answer it in the thread; change code only if the answer shows a real problem.
- **A suggestion you disagree with**, or one that would change the scope of the task: don't apply
  it; reply with a short, concrete reason and leave the thread for the reviewer.

## 3. Apply the changes

Make the changes, then run git:commit. Group the fixes into commits by topic, not one commit per
comment, and follow the repository's message convention. Then push (`git push`; after a rebase
`git push --force-with-lease`) and check CI as in git:mr step 4.

## 4. Reply

Reply in each discussion you handled, briefly: what changed and the short hash of the commit, or the
answer or reason. Don't resolve the threads yourself; the reviewer resolves them. No AI attribution
in replies.

## 5. Summary

Report: how many discussions were addressed, which ones are left for the reviewer and why, the new
commits, and the CI state.
