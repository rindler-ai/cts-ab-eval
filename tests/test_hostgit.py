"""Host git on the agent's repo (archive, marker base check, grader restore) never runs what the repo's own
config names: fsmonitor and hooks are overridden, diff programs are off, and a filter, an fsmonitor or a
config include makes the archive refuse (the run folder stays for a person)."""
import os
import shutil
import subprocess
import tempfile
import unittest

from ctsab import driver, markers, repo_setup

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@localhost", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}


class HostGitTest(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="ctsab-hg-"))
        self.cfg = {"paths": {"runs_root": os.path.join(self.d, "runs"), "archive_dir": os.path.join(self.d, "archive")}}
        self.run = driver.Run(self.cfg, "abc123")
        os.makedirs(self.run.out)
        os.makedirs(self.run.repo)
        self.g("init", "-q", "-b", "work")
        self.w("a.go", "package a\n\nfunc Add(a, b int) int { return a - b }\n")
        self.w("notes.txt", "base line\n")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "prepared base")
        self.prepared = self.g("rev-parse", "HEAD")
        self.marker = os.path.join(self.d, "RAN-ON-HOST")
        self.hook = os.path.join(self.d, "hook.sh")
        with open(self.hook, "w") as fh:
            fh.write(f"#!/bin/sh\ntouch {self.marker}\ncat\n")
        os.chmod(self.hook, 0o755)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def g(self, *a, check=True):
        return subprocess.run(["git", "-C", self.run.repo, *a], check=check, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL,       # the fixture hook ends in cat: never inherit an open stdin
                              env=dict(os.environ, **GIT_ENV)).stdout.strip()

    def w(self, rel, text):
        p = os.path.join(self.run.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)

    def agent_edits(self):
        self.w("a.go", "package a\n\nfunc Add(a, b int) int { return a + b }\n")
        self.w("notes.txt", "base line\nagent line\n")
        self.w("näme.txt", "a new file with a non-ASCII name\n")

    def test_fsmonitor_never_runs(self):
        self.g("config", "core.fsmonitor", self.hook)
        self.g("status", check=False)                            # plain git runs it: the probe is real
        self.assertTrue(os.path.exists(self.marker), "plain git did not run the fsmonitor; probe is void")
        os.remove(self.marker)
        repo_setup.agent_git(self.run.repo, "status")
        repo_setup.agent_git(self.run.repo, "add", "-A", env={"GIT_INDEX_FILE": os.path.join(self.d, "idx")})
        self.assertFalse(os.path.exists(self.marker))
        with self.assertRaisesRegex(repo_setup.SetupError, "core.fsmonitor"):
            driver.archive(self.cfg, self.run, self.prepared)
        self.assertFalse(os.path.exists(os.path.join(self.cfg["paths"]["archive_dir"], "abc123")))
        self.g("config", "core.fsmonitor", "false")              # switched off is fine
        repo_setup.check_agent_repo(self.run.repo)

    def test_filter_and_include_refused(self):
        self.agent_edits()
        self.w(".gitattributes", "*.txt filter=probe\n")
        self.g("config", "filter.probe.clean", self.hook)
        with self.assertRaisesRegex(repo_setup.SetupError, "filter.probe.clean"):
            driver.archive(self.cfg, self.run, self.prepared)
        self.assertFalse(os.path.exists(self.marker))
        self.g("config", "--unset", "filter.probe.clean")
        inc = os.path.join(self.d, "more.cfg")
        with open(inc, "w") as fh:
            fh.write(f"[filter \"probe\"]\n\tclean = {self.hook}\n")
        self.g("config", "include.path", inc)
        with self.assertRaisesRegex(repo_setup.SetupError, "include.path"):
            repo_setup.check_agent_repo(self.run.repo)
        self.g("config", "--unset", "include.path")
        self.g("config", "extensions.worktreeConfig", "true")
        with open(os.path.join(self.run.repo, ".git", "config.worktree"), "w") as fh:
            fh.write(f"[core]\n\tfsmonitor = {self.hook}\n")
        with self.assertRaisesRegex(repo_setup.SetupError, "core.fsmonitor"):
            repo_setup.check_agent_repo(self.run.repo)

    def test_git_dir_must_be_plain(self):
        shutil.move(os.path.join(self.run.repo, ".git"), os.path.join(self.d, "elsewhere.git"))
        with open(os.path.join(self.run.repo, ".git"), "w") as fh:
            fh.write(f"gitdir: {os.path.join(self.d, 'elsewhere.git')}\n")
        with self.assertRaisesRegex(repo_setup.SetupError, "not a plain folder"):
            repo_setup.check_agent_repo(self.run.repo)

    def test_archive_ignores_diff_programs_and_patch_settings(self):
        self.agent_edits()
        self.w(".gitattributes", "*.go diff=probe\n")
        for k, v in (("diff.external", self.hook), ("diff.probe.textconv", self.hook), ("diff.probe.command", self.hook),
                     ("color.ui", "always"), ("diff.noprefix", "true"), ("core.hooksPath", self.d),
                     ("core.excludesFile", os.path.join(self.d, "hide"))):
            self.g("config", k, v)
        with open(os.path.join(self.d, "hide"), "w") as fh:
            fh.write("*.txt\n")                                  # would hide the agent's new files from the patch
        self.g("add", "-A")
        self.g("commit", "-q", "--no-verify", "-m", "agent commit")
        res = driver.archive(self.cfg, self.run, self.prepared)
        self.assertFalse(os.path.exists(self.marker), "a repo-configured program ran on the host")
        with open(os.path.join(res["archive_dir"], "final.patch")) as fh:
            patch = fh.read()
        self.assertNotIn("\x1b[", patch)
        self.assertIn("diff --git a/a.go b/a.go", patch)
        self.assertIn("+func Add(a, b int) int { return a + b }", patch)
        self.assertIn("+agent line", patch)
        self.assertEqual(res["commits"], 1)
        self.assertGreater(res["patch_bytes"], 0)
        self.assertTrue(os.path.exists(os.path.join(res["archive_dir"], "after", "näme.txt")))

    def test_marker_base_check_uses_the_hardened_git(self):
        self.w("long.txt", "a line long enough to count\n")
        self.g("add", "-A")
        self.g("commit", "-q", "--no-verify", "-m", "more")
        rev = self.g("rev-parse", "HEAD")
        self.g("config", "core.fsmonitor", self.hook)            # the agent sets it after the base
        self.w("dirty.txt", "untracked\n")
        self.assertTrue(markers.in_base((self.run.repo, rev), "a line long enough to count", {}))
        self.assertFalse(markers.in_base((self.run.repo, rev), "a line never in the base tree", {}))
        self.assertFalse(os.path.exists(self.marker))

    def test_a_refused_archive_leaves_the_run_folder(self):
        self.g("config", "filter.probe.smudge", self.hook)
        with self.assertRaises(repo_setup.SetupError):
            driver.archive(self.cfg, self.run, self.prepared)
        self.assertTrue(os.path.isdir(self.run.repo))
        self.assertFalse(os.path.exists(os.path.join(self.cfg["paths"]["archive_dir"], "abc123")))


if __name__ == "__main__":
    unittest.main()
