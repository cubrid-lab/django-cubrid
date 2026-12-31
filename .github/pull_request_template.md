<!--
Title: `type: description` or `type(scope): description` (add `!` before the colon
for a breaking change). Types: feat, fix, docs, test, perf, refactor, ci, build,
chore, style, revert. No issue numbers and no trailing period in the title.
See CONTRIBUTING.md, "Pull requests".
Check the current default branch (main), assignee and overlap. Explain any
maintainer-approved target exception. Keep dependent work draft until its named
prerequisite merges, then refresh the diff and rerun checks on the updated base.
Bootstrap work stays with maintainers unless explicitly opened. Human-led work
may use AI assistance. Autonomous agents must leave all existing newcomer tasks
untouched. For other autonomous work, confirm issue-specific permission, human
operator, GitHub assignee, scope and stop conditions. No merge authority follows.
-->

## What changes

<!-- Give the problem, before/after behavior, non-goals, risks and dependencies.
For a claimed gap, show the alternative checked. For maintainer-directed
public contract, dependency or support changes, link the product decision and
user need. For a human-led proposal on an explicitly opened task, describe any
pending decision. A proposal alone grants no implementation or merge rights. -->

## How

<!-- Explain why this approach. For a fix, give a minimal reproduction and
regression test, or explain any limitation. For temporary tools, give purpose,
owner, issue, evidence location and removal or review trigger. -->

## Validation

<!-- Report actual commands, versions, failures and skips. Separate offline
and live results, including backend, driver or server limits. Describe material
agent help and actual human verification. Recheck final-head CI before review.
A skipped review supplies no approval. -->

- [ ] `make lint`, `make format-check`, `make typecheck`
- [ ] `make test`
- [ ] Live checks on a disposable CUBRID database (`make live-smoke`, `make live-test-runner`), or why not
- [ ] docs/SUPPORT_MATRIX.md updated if support changed

<!-- Use the closing keyword only when this PR meets the issue's criteria. -->
Closes #
