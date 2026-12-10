"""bin/oracle-validate on the synthetic fixture: the real grader checks, in the arms' sandbox, at base and fix,
each on a checkout made by the arms' own preparation, leaving the source clone untouched. Runs go and node
(a few seconds)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ctsab import validate  # noqa: E402
from tests.fixture import build_fixture  # noqa: E402

REAL_HOME = os.path.realpath(os.path.expanduser("~"))


def git(root, *a):
    return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True, check=True).stdout.strip()


class ValidateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="ctsab-val-"))
        work = os.path.join(cls.tmp, "work")
        cls.fx = build_fixture(os.path.join(work, "src"))
        src = cls.fx["root"]
        cls.start = git(src, "rev-parse", "HEAD")
        rows = {"TestAdd": "internal/calc/calc_test.go", "TestSub": "internal/calc/calc_test.go",
                "says hello": "app/test/greet.test.mjs", "names the person": "app/test/greet.test.mjs",
                "TestSkillPresent": "internal/docs/docs_test.go"}
        base = {"status": "verified", "parent_sha": cls.fx["base"], "fix_sha": cls.fx["fix"],
                "oracle_files": ["internal/calc/calc_test.go", "app/test/greet.test.mjs"], "row_files": rows}
        verdicts = {"entries": {
            "good": dict(base, oracle_red=["TestAdd", "says hello"], guard_tests=["TestSub", "names the person"]),
            # a row that passes at the base declared fail-to-pass: validation must say not ok
            "wrong": dict(base, oracle_red=["TestAdd", "TestSub"], guard_tests=[]),
            # a row whose file is not laid over: never validated, never frozen
            "unlaid": dict(base, oracle_red=["TestAdd"], row_files=dict(rows, TestAdd="internal/other/x_test.go")),
            # a guard row green on the raw tree but red on the arms' checkout (it reads a prepared-away skill)
            "prepared_away": dict(base, oracle_files=base["oracle_files"] + ["internal/docs/docs_test.go"],
                                  oracle_red=["TestAdd"], guard_tests=["TestSub", "TestSkillPresent"]),
        }}
        cfg = {
            "paths": {"work_dir": work, "runs_root": os.path.join(cls.tmp, "runs"), "source_repo": src,
                      "oracle_gocache": os.path.join(work, "gocache"),
                      "gomodcache": subprocess.run(["go", "env", "GOMODCACHE"], capture_output=True, text=True).stdout.strip(),
                      "heavy_pause": os.path.join(REAL_HOME, ".local/state/session-guard/HEAVY-PAUSE"),
                      "archive_dir": os.path.join(cls.tmp, "archive")},
            "run": {"require_durable_runs_root": False},
            "repo_setup": {"delete_paths": [".claude/skills"]},
            "oracle": {"go": {}, "node": {"cwd": "."}, "timeout_s": 300},
            "box": {"load_factor": 1.3, "min_free_gb": 20},
        }
        cls.cfg_path = os.path.join(cls.tmp, "cfg.json")
        json.dump(cfg, open(cls.cfg_path, "w"))
        cls.vpath = os.path.join(cls.tmp, "verdicts.json")
        json.dump(verdicts, open(cls.vpath, "w"))
        cls.out = os.path.join(work, "validation.json")
        cls.rc = validate.main(["--config", cls.cfg_path, "--verdicts", cls.vpath,
                                "--keys", "good,wrong,unlaid,prepared_away", "--out", cls.out, "--n", "2"])
        cls.rec = json.load(open(cls.out))["tasks"]
        cls.src = src

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        pending = [r.get("reason") for r in self.rec.values() if r.get("status") == "pending"]
        if pending:
            self.skipTest(f"left pending (box gate or listener check, by design): {pending[0]}")

    def test_good_oracle_validates(self):
        r = self.rec["good"]
        self.assertTrue(r["ok"], json.dumps(r, indent=1))
        self.assertEqual(r["phases"]["base"]["per_test"]["go:./internal/calc::TestAdd"], ["fail", "fail"])
        self.assertEqual(r["phases"]["fix"]["per_test"]["node:app/test/greet.test.mjs::says hello"], ["pass", "pass"])

    def test_record_carries_the_harness_and_prepared_base(self):
        from ctsab.common import harness_hashes
        r = self.rec["good"]
        self.assertEqual(r["harness_sha256"], harness_hashes())
        self.assertNotEqual(r["prepared_base"], self.fx["base"])

    def test_row_needing_the_raw_tree_is_not_ok(self):
        r = self.rec["prepared_away"]
        self.assertFalse(r["ok"])
        self.assertEqual(r["phases"]["base"]["per_test"]["go:./internal/docs::TestSkillPresent"], ["fail", "fail"])

    def test_wrong_role_is_not_ok(self):
        r = self.rec["wrong"]
        self.assertFalse(r["ok"])
        self.assertTrue(any("not red" in w for w in r["phases"]["base"]["why"]), r)

    def test_unlaid_row_file_is_unfreezable(self):
        self.assertEqual(self.rec["unlaid"]["status"], "unfreezable")
        self.assertIn("does not lay over", self.rec["unlaid"]["reason"])

    def test_clone_left_clean_where_it_was(self):
        self.assertEqual(git(self.src, "status", "--porcelain", "--untracked-files=all"), "")
        self.assertEqual(git(self.src, "rev-parse", "HEAD"), self.start)
        self.assertEqual(os.listdir(os.path.join(self.tmp, "runs")), [], "scratch folders removed")


if __name__ == "__main__":
    unittest.main()
