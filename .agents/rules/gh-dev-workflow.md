---
trigger: always_on
---

# GitHub Development Workflow

For every development task:

1. **Issue:** Find or create a GitHub issue with requirements, acceptance criteria, and tests.
2. **Branch:** Create a feature branch linked to the issue. Never work directly on main.
3. **Draft PR:** Open a draft pull request referencing the issue.
4. **Implement:** Write the code and tests. Commit and push changes.
5. **Validate:** Run tests, linting, and type checks. Fix failures.
6. **Review:** Perform a code review of the PR diff, checking correctness, security, edge cases, and maintainability.
7. **Iterate:** Fix review findings and rerun checks. If an independent reviewer is available, request a separate review.
8. **Ready:** Mark the PR ready for human review and summarize changes, tests, and outstanding risks.
9. **Merge:** Wait for my explicit approval before merging.

Never bypass CI, expose secrets, or perform destructive operations without approval.