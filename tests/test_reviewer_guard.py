"""Run with: python3 -m unittest discover tests"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

GUARD = pathlib.Path(__file__).parent.parent / ".claude/hooks/reviewer_guard.py"


class ReviewerGuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = tmp.name

    def run_guard(self, stdin):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": self.project}
        return subprocess.run([sys.executable, str(GUARD)], input=stdin, env=env, capture_output=True, text=True)

    def call(self, tool, agent="reviewer", **tool_input):
        payload = {"tool_name": tool, "tool_input": tool_input, "cwd": self.project}
        if agent:
            payload["agent_type"] = agent
        return self.run_guard(json.dumps(payload)).returncode

    def test_reviewer_can_run_read_only_git(self):
        for command in [
            "git diff main...HEAD",
            "git --no-pager diff --stat main...feature/x -- src/a.py",
            "git log --oneline main..HEAD",
            "git show HEAD:src/a.py",
            "git status --porcelain",
            "git blame src/a.py",
        ]:
            with self.subTest(command):
                self.assertEqual(self.call("Bash", command=command), 0)

    def test_reviewer_cannot_run_anything_else(self):
        for command in [
            "",
            "git",
            "npm test",
            "rm -rf src",
            "git commit -am x",
            "git checkout main",
            "git push",
            "git diff; rm a",
            "git diff && rm a",
            "git diff | tee a",
            "git diff > a",
            "git diff $(rm a)",
            "git diff `rm a`",
            "git diff\nrm a",
            "git diff --output=a",
            "git diff --output a",
            "git diff --outp=a",
            'git diff "--output=a"',
            "git diff --out\\put=a",
            "git diff --{output=a,stat}",
            "git -c diff.external=rm diff",
            "GIT_EXTERNAL_DIFF=rm git diff",
            "git diff 'unclosed",
        ]:
            with self.subTest(command):
                self.assertEqual(self.call("Bash", command=command), 2)

    def test_reviewer_can_write_only_the_verdict(self):
        inside = lambda path: os.path.join(self.project, path)
        self.assertEqual(self.call("Write", file_path=inside(".pipeline/verdict.md")), 0)
        for path in ["src/a.py", ".pipeline/specs.md", ".pipeline/../verdict.md", "verdict.md"]:
            with self.subTest(path):
                self.assertEqual(self.call("Write", file_path=inside(path)), 2)

    def test_reviewer_cannot_edit(self):
        self.assertEqual(self.call("Edit", file_path=os.path.join(self.project, ".pipeline/verdict.md")), 2)

    def test_everyone_else_is_unaffected(self):
        for agent in [None, "planner", "coder", "tester"]:
            with self.subTest(agent):
                self.assertEqual(self.call("Bash", agent=agent, command="rm a && npm test"), 0)
                self.assertEqual(self.call("Write", agent=agent, file_path="/anywhere"), 0)

    def test_unreadable_input_blocks(self):
        self.assertEqual(self.run_guard("not json").returncode, 2)


if __name__ == "__main__":
    unittest.main()
