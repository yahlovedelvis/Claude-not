#!/usr/bin/env python3
"""PreToolUse hook that keeps the reviewer agent read-only.

It applies only to calls made by the `reviewer` subagent. For those it allows:
  - Bash:  one plain read-only git command
  - Write: .pipeline/verdict.md
and blocks the rest. Exit code 2 blocks the call and shows stderr to the agent.
"""
import json
import os
import shlex
import sys

READ_ONLY_GIT = {"diff", "log", "show", "status", "blame"}
# Anything that could chain, redirect, substitute or expand into another command.
SHELL_SYNTAX = set(";&|<>$`(){}\n\r")


def bash_problem(command):
    if SHELL_SYNTAX & set(command):
        return "run one plain git command, without pipes, redirects, chaining or substitution"
    try:
        words = shlex.split(command)
    except ValueError:
        return "the command could not be parsed"
    if words[:2] == ["git", "--no-pager"]:
        del words[1]
    if len(words) < 2 or words[0] != "git" or words[1] not in READ_ONLY_GIT:
        return "only these are allowed: " + ", ".join(f"git {c}" for c in sorted(READ_ONLY_GIT))
    for word in words[2:]:
        # `git diff --output=FILE` writes a file, and git accepts shortened option names.
        name = word.split("=", 1)[0]
        if name.startswith("--o") and "--output".startswith(name):
            return "--output writes a file"
    return None


def write_problem(file_path, project_dir):
    allowed = os.path.join(os.path.realpath(project_dir), ".pipeline", "verdict.md")
    if os.path.realpath(os.path.join(project_dir, file_path)) != allowed:
        return "the only file you can write is .pipeline/verdict.md"
    return None


def main():
    call = json.load(sys.stdin)
    if call.get("agent_type") != "reviewer":
        return None
    tool, args = call.get("tool_name"), call.get("tool_input") or {}
    if tool == "Bash":
        return bash_problem(args.get("command", ""))
    if tool == "Write":
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or call.get("cwd") or os.getcwd()
        return write_problem(args.get("file_path", ""), project_dir)
    return f"{tool} is not available to you"


if __name__ == "__main__":
    try:
        problem = main()
    except Exception as error:  # A guard that crashes must block, not let the call through.
        problem = f"the guard failed ({error!r})"
    if problem:
        print(f"Blocked, the reviewer is read-only: {problem}.", file=sys.stderr)
        sys.exit(2)
