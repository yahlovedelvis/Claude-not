# Video transcript: "How to Build a Dev Team with 4 AI Agents in Claude"

TikTok video by @ray_fu, 1:05 long. Speech ends at 1:01.

The transcript was made with two speech recognition models and corrected against the captions burned into the video.

## Spoken

**[0:00]** Most people don't realize that you can set up four AI agents to work together as a dev team to ship out features while you are asleep. This is how you set it up.

**[0:06]** Create four specialized agents.

**[0:07]** The planner agent takes your vague feature request and turns it into a detailed spec with the exact file path, function signatures, and edge cases. Use Opus 4.8 as the driver because the quality of the plan sets the ceiling for everything else.

**[0:16]** The coder agent reads the spec and builds exactly what it says. Use Sonnet 4.6 to save cost because it has already an exact implementation path.

**[0:22]** The tester agent reads what the coder builds and writes test cases covering the edge cases and the happy path.

**[0:26]** The reviewer agent is read-only. It cannot edit any code. It reads the specs, the changes, runs a git diff, and gives a verdict before touching the main branch.

**[0:33]** This is the most important part. Each agent writes to a shared folder called `.pipeline` where the next agent can read it. For example, the planner agent gets his from `.pipeline/specs.md`, and the coder agent gets his from `.pipeline/changes.md`, and so on. This is necessary so that every agent has context from the agent before it.

**[0:46]** Create one slash command that chains all of them together, so that when you have a feature like "add rate limiting to the login endpoint", it hands directly to the planner agent through to the reviewer agent at the end of the loop.

**[0:54]** I created a detailed step-by-step guide on how to set this up. Just like the video and comment "dev" and I'll send it to you. Follow for more advice on making money and running your business with tech and AI.

## Shown on screen but not spoken

- The slash command is `/ship`, as in `/ship add rate limiting to the login endpoint`.
- The handoff files:

  | File | Written by | Read by |
  |---|---|---|
  | `.pipeline/specs.md` | Planner | Coder |
  | `.pipeline/changes.md` | Coder | Tester |
  | `.pipeline/test-results.md` | Tester | Reviewer |
  | `.pipeline/verdict.md` | Reviewer | You |

- The reviewer reads the specs, changes and test results, and runs `git diff main...feature/<name>`. It says "I will not write or modify any file", then lists each spec requirement as a check with evidence and ends with an approval.
- The planner's spec has the sections Files to modify, Function signatures and Edge cases to handle, and its edge cases also go to the tester.

## Where the speech and the screen differ

At 0:37 the speaker says the planner "gets his from" `specs.md` and the coder "gets his from" `changes.md`. The screen shows those are the files each agent *writes*. This project follows the screen, because the chain only works that way round.
