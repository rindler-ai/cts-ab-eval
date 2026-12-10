"""bin/oracle-validate builds each phase's tree with the arms' own checkout preparation and records the
harness files it ran under; bin/freeze-manifest refuses a record made under other files. The checks
themselves are replaced by a stand-in that reads the tree (no sandbox), so this runs anywhere; the
real checks in the sandbox are tests/test_validate.py."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from ctsab import common, freeze, oracle, repo_setup, sandbox, validate
from tests.fixture import build_fixture

ROWS = {"TestAdd": "internal/calc/calc_test.go", "TestSub": "internal/calc/calc_test.go",
        "TestSkillPresent": "internal/docs/docs_test.go"}


def git(root, *a):
    return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True, check=True).stdout.strip()


class PreparedValidationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="ctsab-valp-"))
        work = os.path.join(cls.tmp, "work")
        cls.fx = build_fixture(os.path.join(work, "src"))
        cls.src = cls.fx["root"]
        cls.start = git(cls.src, "rev-parse", "HEAD")
        base = {"status": "verified", "parent_sha": cls.fx["base"], "fix_sha": cls.fx["fix"], "row_files": ROWS,
                "oracle_files": ["internal/calc/calc_test.go", "internal/docs/docs_test.go"]}
        cls.entries = {
            "good": dict(base, oracle_red=["TestAdd"], guard_tests=["TestSub"]),
            # green on the raw tree, red on the arms' checkout (its skill folder is prepared away)
            "prepared_away": dict(base, oracle_red=["TestAdd"], guard_tests=["TestSub", "TestSkillPresent"]),
        }
        cls.runs = os.path.join(cls.tmp, "runs")
        os.makedirs(cls.runs)
        cls.cfg = {
            "paths": {"work_dir": work, "runs_root": cls.runs, "source_repo": cls.src,
                      "oracle_gocache": os.path.join(work, "gocache"), "gomodcache": os.path.join(work, "modcache"),
                      "archive_dir": os.path.join(cls.tmp, "archive")},
            "run": {"require_durable_runs_root": False},
            "repo_setup": {"delete_paths": [".claude/skills"],
                           "line_edits": [{"id": "gui", "file": "CLAUDE.md",
                                           "regex": r" ?For app behaviour changes, use the GUI driver skill while CI runs;",
                                           "replace": ""}]},
        }
        cls.seen = []

        def fake_checks(cfg, task, repo, env, profile, log_dir=None, n_exec=3):
            """Stands in for the sandboxed go runs: a row's result follows the tree it is given."""
            fixed = "return a + b" in open(os.path.join(repo, "internal/calc/calc.go")).read()
            skill = os.path.exists(os.path.join(repo, ".claude/skills/drive-app/SKILL.md"))
            cls.seen.append({"repo": repo, "fixed": fixed, "skill": skill, "profile": profile,
                             "hidden": "TestAdd" in open(os.path.join(repo, "internal/calc/calc_test.go")).read(),
                             "claude_md": open(os.path.join(repo, "CLAUDE.md")).read()})
            per = {}
            for g in oracle.group_checks(task):
                for t in g["tests"]:
                    ok = {"TestAdd": fixed, "TestSkillPresent": skill}.get(t["name"], True)
                    per[f"{g['kind']}:{g['target']}::{t['name']}"] = {
                        "role": t["role"], "scope": t["scope"], "results": ["pass" if ok else "fail"] * n_exec}
            return {"status": "graded", "per_test": per, "flags": {}}

        with mock.patch.object(oracle, "run_checks", side_effect=fake_checks), \
                mock.patch.object(validate, "box_gate", return_value=(0, "ok")), \
                mock.patch.object(sandbox, "listening_ports", return_value=({5432}, {})):
            cls.cfg_path = os.path.join(cls.tmp, "cfg.json")
            with open(cls.cfg_path, "w") as fh:
                json.dump(cls.cfg, fh)
            vpath = os.path.join(cls.tmp, "verdicts.json")
            with open(vpath, "w") as fh:
                json.dump({"entries": cls.entries}, fh)
            cls.out = os.path.join(work, "validation.json")
            cls.rc = validate.main(["--config", cls.cfg_path, "--verdicts", vpath, "--keys", "good,prepared_away",
                                    "--out", cls.out, "--n", "2"])
        with open(cls.out) as fh:
            cls.record = json.load(fh)
        cls.rec = cls.record["tasks"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_checks_ran_on_the_arms_prepared_checkout(self):
        self.assertEqual(len(self.seen), 4)                  # two keys x base, fix
        for s in self.seen:
            self.assertTrue(s["repo"].startswith(self.runs + os.sep), s["repo"])   # never the source clone
            folder = os.path.basename(os.path.dirname(s["repo"]))                  # a run can list the runs root
            self.assertTrue(folder.startswith("scratch-"), folder)
            self.assertFalse(any(k in folder for k in ("good", "prepared_away", "validate")), folder)
            self.assertFalse(s["skill"], "the preparation removes the project skills")
            self.assertNotIn("GUI driver skill", s["claude_md"])
            self.assertTrue(s["hidden"], "the oracle file is laid over at the fix version")
            self.assertEqual(os.path.dirname(s["profile"]), os.path.dirname(s["repo"]))   # the grader's profile
        self.assertEqual([s["fixed"] for s in self.seen[:2]], [False, True])

    def test_record_carries_prepared_base_and_harness_hashes(self):
        r = self.rec["good"]
        self.assertTrue(r["ok"], json.dumps(r, indent=1))
        self.assertEqual(r["harness_sha256"], common.harness_hashes())
        self.assertEqual(set(r["harness_sha256"]), {"sandbox/arm.sb.tmpl", "ctsab/sandbox.py", "ctsab/oracle.py",
                                                    "ctsab/repo_setup.py"})
        self.assertNotEqual(r["prepared_base"], self.fx["base"])      # the preparation commit, not the raw base
        self.assertEqual(r["phases"]["base"]["prepared"], r["prepared_base"])

    def test_a_row_that_needs_the_raw_tree_is_not_ok(self):
        """The review's case: a guard row that reads a prepared-away file would have passed on the raw base."""
        r = self.rec["prepared_away"]
        self.assertFalse(r["ok"])
        self.assertEqual(r["phases"]["base"]["per_test"]["go:./internal/docs::TestSkillPresent"], ["fail", "fail"])
        self.assertTrue(any("pass_to_pass row not green" in w for w in r["phases"]["base"]["why"]), r)

    def test_source_clone_untouched_and_scratch_removed(self):
        self.assertEqual(git(self.src, "status", "--porcelain", "--untracked-files=all"), "")
        self.assertEqual(git(self.src, "rev-parse", "HEAD"), self.start)
        self.assertEqual(os.listdir(self.runs), [])

    def test_freeze_checks_the_harness_and_pins_the_prepared_base(self):
        st = os.path.join(self.tmp, "st")
        os.makedirs(st, exist_ok=True)
        for k in self.entries:
            with open(os.path.join(st, f"{k}.md"), "w") as fh:
                fh.write("statement\n")
        verdicts = {"entries": self.entries}
        out = os.path.join(self.tmp, "frozen", "m.json")
        stale = json.loads(json.dumps(self.record))
        stale["tasks"]["good"]["harness_sha256"]["ctsab/sandbox.py"] = "0" * 64
        with self.assertRaisesRegex(SystemExit, "other versions of ctsab/sandbox.py"):
            freeze.freeze(self.cfg, verdicts, ["good"], st, set(), out, stale)
        del stale["tasks"]["good"]["harness_sha256"]
        with self.assertRaisesRegex(SystemExit, "no harness hashes"):
            freeze.freeze(self.cfg, verdicts, ["good"], st, set(), out, stale)
        with self.assertRaisesRegex(SystemExit, "not ok"):
            freeze.freeze(self.cfg, verdicts, ["prepared_away"], st, set(), out, self.record)
        freeze.freeze(self.cfg, verdicts, ["good"], st, set(), out, self.record)
        with open(out) as fh:
            task = json.load(fh)["tasks"][0]
        self.assertEqual(task["prepared_base"], self.rec["good"]["prepared_base"])
        # an arm's checkout comes out as the validated prepared base, or the run does not start
        repo = os.path.join(self.tmp, "arm", "repo")
        repo_setup.make_checkout(self.cfg, task, repo)
        bad = dict(task, prepared_base="f" * 40)
        with self.assertRaisesRegex(repo_setup.SetupError, "differs from the manifest"):
            repo_setup.make_checkout(self.cfg, bad, os.path.join(self.tmp, "arm2", "repo"))

    def test_a_changed_harness_is_validated_again(self):
        calls = []
        with mock.patch.object(validate, "validate_one", side_effect=lambda *a, **k: calls.append(a[2]) or
                               {"status": "done", "ok": True, "phases": {}}), \
                mock.patch.object(validate, "harness_hashes", return_value={"ctsab/oracle.py": "1" * 64}):
            vpath = os.path.join(self.tmp, "verdicts.json")
            out = os.path.join(self.tmp, "copy.json")
            shutil.copyfile(self.out, out)
            validate.main(["--config", self.cfg_path, "--verdicts", vpath, "--keys", "good", "--out", out])
        self.assertEqual(calls, ["good"])


if __name__ == "__main__":
    unittest.main()
