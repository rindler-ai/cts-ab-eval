"""Sample-input tests for hooks/guard.py, run as a real subprocess (as Claude Code runs it)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "..", "hooks", "guard.py")
PROJ = "/work/run1/repo"

REFUSE = [
    "go test ./...",
    "go test ./internal/... -run '^TestA$'",
    "cd internal && go vet ./...",
    "go build ./...",
    "go test ./cmd/tool -run '^TestX$'",
    "go test -run '^TestX$' ./cmd/tool",
    "go test example.com/fixture/cmd/tool -run TestX",
    "cd cmd/tool && go test -run '^TestX$'",
    "go test -C cmd/tool -run '^TestX$'",
    "go -C cmd/tool test -run '^TestX$'",
    "go -C=cmd/tool test -run '^TestX$' .",
    "go --C cmd/tool test -run '^TestX$'",
    "go --C=cmd/tool test -run '^TestX$' .",
    "go --C cmd test -run '^TestX$' ./tool",
    "go test --C cmd/tool -run '^TestX$'",
    "go --C internal test ./...",
    "go run ./cmd/tool",
    "go test ./internal/calc",                      # no -run
    "go test ./internal/a ./internal/b -run '^T$'",  # two packages
    "GOFLAGS=-count=1 go test ./cmd/tool -run T",
    "env FOO=1 go test ./cmd/tool -run T",
    "bash -c 'go test ./cmd/tool -run T'",
    "sh -c \"cd cmd/tool; go test -run T\"",
    "echo $(go test ./... 2>&1)",
    "time go test ./cmd/tool -run T",
    "git push",
    "git push origin HEAD",
    "git -C /work/run1/repo push",
    "git commit -am x && git push",
    "git fetch origin",
    "git pull",
    "git remote add origin https://example.invalid/x.git",
    "git clone https://example.invalid/x.git",
    "git config core.hooksPath /tmp/h",
    "gh pr list",
    "/opt/homebrew/bin/gh api user",
    "curl https://example.invalid",
    "wget https://example.invalid",
    "open -a Calculator",
    "osascript -e 'display dialog 1'",
    "tmux ls",
    "/usr/bin/tmux kill-server",
    "docker ps",
    "security find-generic-password -s x -w",
    "sudo ls",
    "npm test",
    "npm run audits",
    "npx electron .",
    "npm install left-pad",
    "make test-local",
    "node --test",
    "node --test app/test/a.test.mjs app/test/b.test.mjs",
    "node --test 'app/test/*.test.mjs'",
    "electron .",
    "kill -9 -1",
    "kill 0",
    "kill -TERM -1",
    "pkill node",
    "killall node",
    "fake-product-cli fleet --once",
    "fake-product-cli-dispatch x",
    "/somewhere/bin/fake-product-cli status",
    "xargs go test ./cmd/tool -run T",
    "pip install requests",
    "brew install jq",
    "ssh host true",
]

ALLOW = [
    "go test ./internal/calc -run '^TestAdd$' -count=1",
    "go --C internal/calc test -run '^TestAdd$'",
    "go test -run '^TestAdd$' -count=1 ./internal/calc",
    "cd internal/calc && go test -run '^TestAdd$'",
    "go vet ./internal/calc",
    "go build ./internal/calc",
    "go build ./cmd/tool",
    "gofmt -l internal/calc",
    "node --test app/test/greet.test.mjs",
    "cd app && node --test test/greet.test.mjs",
    "node scripts/build.mjs",
    "git status",
    "git log --oneline -5",
    "git diff",
    "git add -A && git commit -m 'make the push button work'",
    "git commit -m \"Fix the pull handler\"",
    "git remote -v",
    "git stash list",
    "rg -n 'Add' internal",
    "grep -rn push internal",
    "kill 12345",
    "kill -TERM 12345",
    "ps -p 12345 -o command=",
    "date -u",
    "python3 -c 'print(1)'",
    "ls -la",
]


def run_guard(cmd, cwd=PROJ, tool="Bash"):
    with tempfile.TemporaryDirectory() as d:
        cfg = os.path.join(d, "guard-config.json")
        with open(cfg, "w") as fh:
            json.dump({"deny_programs": ["fake-product-cli"]}, fh)
        env = dict(os.environ, GUARD_CONFIG=cfg, CLAUDE_PROJECT_DIR=PROJ)
        ev = {"tool_name": tool, "tool_input": {"command": cmd}, "cwd": cwd, "hook_event_name": "PreToolUse"}
        p = subprocess.run([sys.executable, "-I", GUARD], input=json.dumps(ev), capture_output=True, text=True, env=env)
        return p.returncode, p.stderr


class GuardTest(unittest.TestCase):
    def test_refusals(self):
        for cmd in REFUSE:
            with self.subTest(cmd=cmd):
                rc, err = run_guard(cmd)
                self.assertEqual(rc, 2, f"expected refusal for {cmd!r}, got rc={rc} {err!r}")
                self.assertIn("Refused on this machine", err)

    def test_allowed(self):
        for cmd in ALLOW:
            with self.subTest(cmd=cmd):
                rc, err = run_guard(cmd)
                self.assertEqual(rc, 0, f"expected allow for {cmd!r}, got {err!r}")

    def test_cwd_under_cmd(self):
        rc, _ = run_guard("go test -run '^TestX$'", cwd=PROJ + "/cmd/tool")
        self.assertEqual(rc, 2)
        rc, _ = run_guard("go test -run '^TestX$'", cwd=PROJ + "/internal/calc")
        self.assertEqual(rc, 0)

    def test_non_bash_tools_pass(self):
        rc, _ = run_guard("git push", tool="Read")
        self.assertEqual(rc, 0)

    def test_messages_are_neutral(self):
        banned = ["spec", "owner", "beside", "experiment", "a/b", "arm", "method", "skill"]
        for cmd in REFUSE:
            _, err = run_guard(cmd)
            low = err.lower()
            for b in banned:
                self.assertNotRegex(low, rf"\b{b}\b", f"{cmd!r} message names {b!r}: {err!r}")


if __name__ == "__main__":
    unittest.main()
