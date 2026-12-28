---
name: ship
description: Ship a feature with the four-agent dev team. Chains planner, coder, tester and reviewer on a new feature branch.
argument-hint: <feature request>
disable-model-invocation: true
allowed-tools: Agent(planner), Agent(coder), Agent(tester), Agent(reviewer), Read, Bash(git status *), Bash(git rev-parse *), Bash(git branch --list *), Bash(git switch -c *), Bash(git add *), Bash(git commit *), Bash(git diff *), Bash(git log *), Bash(python3 --version), Bash(rm -f .pipeline/specs.md .pipeline/changes.md .pipeline/test-results.md .pipeline/verdict.md)
---

Feature request:

<request>
$ARGUMENTS
</request>

Take this request through four agents, strictly in order: planner, coder, tester, reviewer. Each one hands over to the next through a file in `.pipeline/`. You only coordinate. Do not plan, write code, write tests or review yourself, and do not fill in for an agent that fails.

Run every git command as its own plain command, from the project root.

## 1. Prepare

Stop with a short explanation, changing nothing, if any of these is true:

- The request is empty.
- This is not a git repository, or it has no commits (`git rev-parse --verify HEAD` fails).
- `git status --porcelain` prints anything. The user must commit or stash first, so that their unfinished work does not end up in this feature.
- `python3 --version` fails. The hook that keeps the reviewer read-only needs it.

Otherwise:

1. Get the base branch with `git rev-parse --abbrev-ref HEAD`. If that prints `HEAD`, use the commit hash instead.
2. Choose a short kebab-case slug for the feature. If `git branch --list feature/<slug>` shows it is taken, add `-2`, `-3` and so on.
3. Run `git switch -c feature/<slug>`.
4. Clear the previous run: `rm -f .pipeline/specs.md .pipeline/changes.md .pipeline/test-results.md .pipeline/verdict.md`

## 2. Run the agents

For every agent:

- Call the Agent tool with that `subagent_type` and `run_in_background: false`. Do not pass `model`: each agent sets its own.
- Never start an agent before the previous one has finished. If one does run in the background, wait for it to complete.
- Afterwards, read its output file. If the file is missing or empty, stop and go to the report.

| # | subagent_type | Prompt must contain | Output file |
|---|---|---|---|
| 1 | `planner` | The feature request, word for word | `.pipeline/specs.md` |
| 2 | `coder` | "Build the spec in `.pipeline/specs.md`." | `.pipeline/changes.md` |
| 3 | `tester` | "Test the work described in `.pipeline/changes.md` against `.pipeline/specs.md`." | `.pipeline/test-results.md` |
| 4 | `reviewer` | "Review `git diff <base>...HEAD` against the files in `.pipeline/`.", with the base branch filled in | `.pipeline/verdict.md` |

Do not add your own opinions, hints or summaries to the prompts. The files carry the context.

**Commit after the coder and again after the tester.** The reviewer's diff only shows committed work.

1. Run `git status --porcelain --untracked-files=all`.
2. Stage, by name, the files listed under "Files changed" in that agent's output file. Never stage anything that looks like a secret or a build artefact.
3. Commit with `feat: <summary>` after the coder, or `test: <summary>` after the tester.
4. If changed files are left over that the agent did not list, leave them uncommitted and mention them in the report.

If the coder changed no files, stop and go to the report. If tests fail, carry on to the reviewer anyway: the failure belongs in the verdict.

**Check the reviewer.** Run `git status --porcelain --untracked-files=all` and `git rev-parse HEAD` just before and just after it. If either result changed, the review is void: say so in the report.

## 3. Report

Never merge, push or open a pull request. That decision belongs to the user. Report briefly:

- The verdict, taken from the first line of `.pipeline/verdict.md`, or the stage where the pipeline stopped and why.
- The branch, its commits and the test result.
- Any blocking issues, deviations, assumptions or leftover files.
- If approved, the command to merge: `git switch <base> && git merge feature/<slug>`.
