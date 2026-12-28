# Claude-not

A four-agent dev team for [Claude Code](https://code.claude.com/docs). You type one command, and a planner, coder, tester and reviewer take the feature from a vague request to a reviewed branch.

```
/ship add rate limiting to the login endpoint
```

It implements the setup described in a video, transcribed in [docs/video-transcript.md](docs/video-transcript.md). The video uses Opus 4.8 and Sonnet 4.6. This project uses the newest Opus and Sonnet instead.

## How it works

| Stage | Agent | Model | Reads | Writes |
|---|---|---|---|---|
| 1 | Planner | newest Opus | your request, the codebase | `.pipeline/specs.md` |
| 2 | Coder | newest Sonnet | `specs.md` | the code, `.pipeline/changes.md` |
| 3 | Tester | your session's model | `changes.md`, `specs.md` | the tests, `.pipeline/test-results.md` |
| 4 | Reviewer (read-only) | your session's model | all three files, `git diff` | `.pipeline/verdict.md` |

`/ship` creates a `feature/<name>` branch from the branch you are on, runs the agents in order, and commits the code and the tests to it. It ends with a verdict of `APPROVED` or `CHANGES REQUESTED`. **It never merges or pushes.** You do that after reading the verdict.

## Use it in your project

You need Git, Python 3 and an up-to-date Claude Code. Older releases do not know the newest models.

1. Copy `.claude/` and `.pipeline/` into the root of your project. If you already have a `.claude/settings.json`, add the `PreToolUse` hook from this one to yours instead of replacing it.
2. Commit them. `/ship` refuses to start with uncommitted changes, so that your unfinished work does not end up in the feature.
3. Start `claude` in the project and type `/ship` followed by the feature.

## Run it while you are away

In a normal session Claude Code asks before edits and shell commands, so the pipeline waits for you. To run it unattended, allow edits and your own test command up front:

```bash
claude -p "/ship add rate limiting to the login endpoint" \
  --permission-mode acceptEdits \
  --allowedTools "Bash(npm test *)" "Bash(node *)"
```

Replace the `Bash(...)` entries with whatever runs your code and tests. Anything you did not allow is refused, not asked about.

## Change it

- **Models:** edit the `model:` line in `.claude/agents/*.md`. The planner's `opus` and the coder's `sonnet` follow the newest version, with one exception: if your session is itself running an older Opus or Sonnet, the agent from that family uses the session's version. To fix a version, write its full name. The video's versions are `claude-opus-4-8` and `claude-sonnet-4-6`.
- **Agent behaviour:** edit the instructions in the same files.
- **Pipeline order and git steps:** edit `.claude/skills/ship/SKILL.md`.

## How the reviewer is kept read-only

The reviewer has no edit tool. It does need a shell for `git diff` and a way to save its verdict, so a hook (`.claude/hooks/reviewer_guard.py`) limits it to five read-only git commands and to that one file. `/ship` also checks that nothing else changed during the review.

```bash
python3 -m unittest discover tests   # tests for the hook
```
