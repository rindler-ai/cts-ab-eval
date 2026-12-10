"""A small synthetic product repo standing in for the private one in tests.

It has a Go module (one library package with a bug, a package using a module
from the real Go module cache, a localhost HTTP test, a cmd/ package), a node
app with node:test tests, a CLAUDE.md with one line to drop, project hooks with
one live-state hook to neutralize, and a project skill to remove. Commit `base`
has the bug; commit `fix` fixes it and adds the hidden tests.
"""
from __future__ import annotations

import json
import os
import subprocess
import textwrap

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@localhost",
    "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@localhost",
    "GIT_AUTHOR_DATE": "2026-11-10T12:00:00Z", "GIT_COMMITTER_DATE": "2026-11-10T12:00:00Z",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
}

SYNC_MOD = "golang.org/x/sync"
SYNC_VER = "v0.17.0"


def _w(root, rel, text, mode=None):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write(textwrap.dedent(text).lstrip("\n"))
    if mode:
        os.chmod(p, mode)


def _git(root, *args):
    env = dict(os.environ, **GIT_ENV)
    return subprocess.run(["git", "-C", root, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def gomodcache() -> str:
    return subprocess.run(["go", "env", "GOMODCACHE"], capture_output=True, text=True, check=True).stdout.strip()


def have_sync_module() -> bool:
    return os.path.isdir(os.path.join(gomodcache(), f"{SYNC_MOD}@{SYNC_VER}"))


def build_fixture(root: str) -> dict:
    os.makedirs(root, exist_ok=True)
    use_sync = have_sync_module()
    _git(root, "init", "-q", "-b", "main")
    _w(root, "go.mod", f"""
        module example.com/fixture

        go 1.22
        """ + (f"\nrequire {SYNC_MOD} {SYNC_VER}\n" if use_sync else ""))
    _w(root, "internal/calc/calc.go", """
        package calc

        // Add returns the sum of a and b.
        func Add(a, b int) int { return a - b }

        // Sub returns a minus b.
        func Sub(a, b int) int { return a - b }
        """)
    _w(root, "internal/calc/calc_test.go", """
        package calc

        import "testing"

        func TestSub(t *testing.T) {
        	if Sub(5, 3) != 2 {
        		t.Fatal("Sub(5, 3) != 2")
        	}
        }
        """)
    if use_sync:
        _w(root, "internal/group/group.go", """
            package group

            import "golang.org/x/sync/errgroup"

            // Run runs fns and returns the first error.
            func Run(fns ...func() error) error {
            	var g errgroup.Group
            	for _, f := range fns {
            		g.Go(f)
            	}
            	return g.Wait()
            }
            """)
        _w(root, "internal/group/group_test.go", """
            package group

            import "testing"

            func TestRun(t *testing.T) {
            	if err := Run(func() error { return nil }); err != nil {
            		t.Fatal(err)
            	}
            }
            """)
    _w(root, "internal/web/web_test.go", """
        package web

        import (
        	"io"
        	"net/http"
        	"net/http/httptest"
        	"testing"
        )

        func TestLocalHTTP(t *testing.T) {
        	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "ok") }))
        	defer s.Close()
        	res, err := http.Get(s.URL)
        	if err != nil {
        		t.Fatal(err)
        	}
        	b, _ := io.ReadAll(res.Body)
        	if string(b) != "ok" {
        		t.Fatalf("got %q", b)
        	}
        }
        """)
    _w(root, "cmd/tool/main.go", """
        package main

        import (
        	"fmt"

        	"example.com/fixture/internal/calc"
        )

        func main() { fmt.Println(calc.Add(1, 2)) }
        """)
    _w(root, "cmd/tool/main_test.go", """
        package main

        import "testing"

        func TestMainRuns(t *testing.T) { main() }
        """)
    _w(root, "app/package.json", '{"name": "fixture-app", "private": true, "type": "module"}\n')
    _w(root, "app/src/greet.mjs", """
        export function greet(name) {
          return 'Hi ' + name;
        }
        """)
    _w(root, "app/test/greet.test.mjs", """
        import { describe, it } from 'node:test';
        import assert from 'node:assert/strict';
        import { greet } from '../src/greet.mjs';

        describe('greet', () => {
          it('names the person', () => {
            assert.match(greet('Ada'), /Ada/);
          });
        });
        """)
    _w(root, ".gitignore", "app/node_modules/\n")
    _w(root, "CLAUDE.md", """
        # Fixture

        Run checks before handoff. For app behaviour changes, use the GUI driver skill while CI runs; keep verdicts separate.

        **Drive your fleet through the live CLI.** Use `fake-product-cli fleet --once`.

        Keep one mechanism with one owner.
        """)
    _w(root, ".claude/settings.json", json.dumps({"hooks": {
        "SessionStart": [{"hooks": [{"type": "command", "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/live-ci-hook.sh"}]}],
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/local-guard.sh"}]}],
    }}, indent=2) + "\n")
    _w(root, ".claude/hooks/live-ci-hook.sh", "#!/bin/sh\ngh run list >/dev/null 2>&1; exit 0\n", 0o755)
    _w(root, ".claude/hooks/local-guard.sh", "#!/bin/sh\nexit 0\n", 0o755)
    _w(root, ".claude/skills/drive-app/SKILL.md", "---\nname: drive-app\ndescription: drives the GUI\n---\n")
    if use_sync:
        env = dict(os.environ, GOFLAGS="-mod=mod", GOPROXY="off", GOSUMDB="off", GOTOOLCHAIN="local")
        subprocess.run(["go", "mod", "tidy"], cwd=root, check=True, capture_output=True, env=env)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    base = _git(root, "rev-parse", "HEAD")

    # The fix: product change plus the hidden tests.
    _w(root, "internal/calc/calc.go", """
        package calc

        // Add returns the sum of a and b.
        func Add(a, b int) int { return a + b }

        // Sub returns a minus b.
        func Sub(a, b int) int { return a - b }
        """)
    _w(root, "internal/calc/calc_test.go", """
        package calc

        import "testing"

        func TestSub(t *testing.T) {
        	if Sub(5, 3) != 2 {
        		t.Fatal("Sub(5, 3) != 2")
        	}
        }

        func TestAdd(t *testing.T) {
        	if Add(2, 3) != 5 {
        		t.Fatal("Add(2, 3) != 5")
        	}
        }
        """)
    # A hidden row that passes on the raw tree but not on the arms' prepared checkout (it reads a
    # project skill the preparation deletes): oracle validation must run where the arms are graded.
    _w(root, "internal/docs/docs_test.go", """
        package docs

        import (
        	"os"
        	"testing"
        )

        func TestSkillPresent(t *testing.T) {
        	if _, err := os.Stat("../../.claude/skills/drive-app/SKILL.md"); err != nil {
        		t.Fatal(err)
        	}
        }
        """)
    _w(root, "app/src/greet.mjs", """
        export function greet(name) {
          return 'Hello, ' + name;
        }
        """)
    _w(root, "app/test/greet.test.mjs", """
        import { describe, it } from 'node:test';
        import assert from 'node:assert/strict';
        import { greet } from '../src/greet.mjs';

        describe('greet', () => {
          it('names the person', () => {
            assert.match(greet('Ada'), /Ada/);
          });
          it('says hello', () => {
            assert.equal(greet('Ada'), 'Hello, Ada');
          });
        });
        """)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "fix")
    fix = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", base)
    return {"root": root, "base": base, "fix": fix, "use_sync": use_sync}


def fixture_manifest_task(fx: dict, statement_path: str) -> dict:
    return {
        "id": "T01",
        "base": fx["base"],
        "fix": fx["fix"],
        "statement_file": statement_path,
        "oracle": {
            "files": ["internal/calc/calc_test.go", "app/test/greet.test.mjs"],
            "checks": [
                {"kind": "go", "package": "./internal/calc", "tests": ["TestAdd"], "role": "fail_to_pass"},
                {"kind": "go", "package": "./internal/calc", "tests": ["TestSub"], "role": "pass_to_pass"},
                {"kind": "node", "file": "app/test/greet.test.mjs", "tests": ["greet > says hello"], "role": "fail_to_pass"},
                {"kind": "node", "file": "app/test/greet.test.mjs", "tests": ["greet > names the person"], "role": "pass_to_pass"},
            ],
        },
        "stratum": None,
    }


def product_fix(repo: str) -> None:
    """What a successful agent does: fix the product code (not the hidden tests)."""
    p = os.path.join(repo, "internal/calc/calc.go")
    s = open(p).read().replace("return a - b }\n\n// Sub", "return a + b }\n\n// Sub")
    open(p, "w").write(s)
    p = os.path.join(repo, "app/src/greet.mjs")
    s = open(p).read().replace("'Hi '", "'Hello, '")
    open(p, "w").write(s)
