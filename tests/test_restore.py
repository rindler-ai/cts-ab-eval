"""Before the overlay, the grader puts the agent's own _test.go files in the oracle's Go packages back as they
are at the prepared base, so a name the agent's tests declare can never collide with a hidden file."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from ctsab import oracle

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@localhost", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}


class RestoreTest(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="ctsab-rst-"))
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(self.repo)
        env = dict(os.environ, **GIT_ENV)
        self.g = lambda *a: subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True,  # noqa: E731
                                           text=True, env=env).stdout.strip()
        self.g("init", "-q", "-b", "work")
        self.w("shelf/shelf.go", "package shelf\n")
        self.w("shelf/a_test.go", "package shelf\n\nfunc TestA(t *testing.T) {}\n")
        self.w("shelf/c_test.go", "package shelf\r\n\r\nfunc TestC(t *testing.T) {}\r\n")    # CRLF kept byte for byte
        self.w("shelf/hidden_test.go", "package shelf\n// the base version\n")
        self.w("shelf/inner/x_test.go", "package inner\n")
        self.w("other/o_test.go", "package other\n")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "prepared base")
        self.prepared = self.g("rev-parse", "HEAD")
        # the agent's work: edits a test, adds one whose name collides with the hidden file, deletes one,
        # edits the hidden file's path, and touches tests in a sub-package and another package
        self.w("shelf/a_test.go", "package shelf\n\nfunc TestA(t *testing.T) {}\nfunc TestRelabel(t *testing.T) {}\n")
        self.w("shelf/b_test.go", "package shelf\n\nfunc TestRelabel(t *testing.T) {}\n")
        os.remove(os.path.join(self.repo, "shelf/c_test.go"))
        self.w("shelf/hidden_test.go", "package shelf\n// the agent's version\n")
        self.w("shelf/inner/x_test.go", "package inner\n// agent\n")
        self.w("other/o_test.go", "package other\n// agent\n")
        self.w("shelf/shelf.go", "package shelf\n// product change stays\n")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "agent")
        self.task = {"fix": "f" * 40, "base": "b" * 40, "oracle": {
            "files": ["shelf/hidden_test.go"], "files_at_base": [],
            "checks": [{"kind": "go", "package": "./shelf", "tests": ["TestRelabel"], "role": "fail_to_pass"}]}}

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def w(self, rel, text):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", newline="") as fh:
            fh.write(text)

    def read(self, rel):
        with open(os.path.join(self.repo, rel), "rb") as fh:
            return fh.read()

    def test_restore(self):
        got = oracle.restore_agent_tests(self.task, self.repo, self.prepared)
        self.assertEqual(got, [{"path": "shelf/a_test.go", "action": "restored"},
                               {"path": "shelf/b_test.go", "action": "removed"},
                               {"path": "shelf/c_test.go", "action": "restored"}])
        self.assertNotIn(b"TestRelabel", self.read("shelf/a_test.go"))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "shelf/b_test.go")))
        self.assertEqual(self.read("shelf/c_test.go"), b"package shelf\r\n\r\nfunc TestC(t *testing.T) {}\r\n")
        self.assertIn(b"agent's version", self.read("shelf/hidden_test.go"))     # left to the overlay
        self.assertIn(b"agent", self.read("shelf/inner/x_test.go"))              # another package
        self.assertIn(b"agent", self.read("other/o_test.go"))
        self.assertIn(b"product change stays", self.read("shelf/shelf.go"))
        self.assertEqual(oracle.restore_agent_tests(self.task, self.repo, self.prepared), [])   # idempotent

    def test_lay_oracle_restores_then_overlays(self):
        def fake_overlay(cfg, task, repo):
            self.assertFalse(os.path.exists(os.path.join(repo, "shelf/b_test.go")), "restore runs first")
            return [{"replaced_agent_file": True}]
        with mock.patch.object(oracle, "overlay", side_effect=fake_overlay):
            laid = oracle.lay_oracle({}, self.task, self.repo, self.prepared)
        self.assertEqual(laid["overlay"], [{"replaced_agent_file": True}])
        self.assertEqual(len(laid["restored_agent_tests"]), 3)

    def test_go_dirs(self):
        t = {"oracle": {"files": ["a/b/x_test.go", "app/t.test.mjs", "root_test.go"], "files_at_base": ["c/y_test.go"],
                        "checks": [{"kind": "go", "package": "./d"}, {"kind": "node", "file": "app/t.test.mjs"}]}}
        self.assertEqual(oracle.oracle_go_dirs(t), [".", "a/b", "c", "d"])


if __name__ == "__main__":
    unittest.main()
