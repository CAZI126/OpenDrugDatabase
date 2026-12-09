# Rules for AI agents

Several AI agents (for example Claude and Codex) may work on this repository at
the same time. These rules keep them from overwriting each other.

## One agent per branch

- Only one agent writes to a branch. End the branch name with the agent's name.
  - Examples: `pbi/45-unit-breaks-claude`, `pbi/45-unit-breaks-codex`,
    `fix/ci-lint-codex`
  - Branches written by the maintainer need no suffix (or use `-po`).
- Never push to another agent's branch. Reading and reviewing it is fine.
  Put requested changes in a PR comment or an issue.

## Avoid conflicts

- Split work by file. If two tasks must change the same file, do them one after
  the other, not at the same time.
- Keep changes small and open the PR early. If `main` has moved, update your
  branch from `main` before opening the PR.

## Reviewing another agent's work

- Judge another agent's work by the PR diff, not by its report.
- State clearly whether you only recorded a hash ("hash recorded, content not
  inspected") or actually inspected the content ("content verified").

## Failures

- Do not delete a failed branch. Before closing it, write in the PR or issue
  why it failed.

## Merging

- `main` is protected: no direct pushes, CI must pass, and the rule also
  applies to admins.
- Only the maintainer presses the Merge button. Agents never merge.
