import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from ctsab import freeze, oracle


class FreezeTest(unittest.TestCase):
    def test_go_single_package(self):
        e = {"oracle_files": ["internal/x/a_test.go"], "oracle_red": ["TestA"], "guard_tests": ["TestB"]}
        c = freeze.checks_for(e)
        self.assertEqual({(x["kind"], x["package"], x["role"], tuple(x["tests"])) for x in c},
                         {("go", "./internal/x", "fail_to_pass", ("TestA",)), ("go", "./internal/x", "pass_to_pass", ("TestB",))})

    def test_node_by_file_prefix(self):
        e = {"oracle_files": ["app/a.test.cts", "app/b.test.cts", "app/support.cts"],
             "oracle_red": ["app/a.test.cts::suite > red"], "guard_tests": ["app/b.test.cts::green"]}
        c = freeze.checks_for(e)
        files = {(x["file"], x["role"], x["tests"][0]) for x in c}
        self.assertIn(("app/a.test.cts", "fail_to_pass", "suite > red"), files)
        self.assertIn(("app/b.test.cts", "pass_to_pass", "green"), files)

    def test_ambiguous_file_is_an_error(self):
        e = {"oracle_files": ["internal/x/a_test.go", "internal/y/b_test.go"], "oracle_red": ["TestA"]}
        with self.assertRaises(ValueError):
            freeze.checks_for(e)

    def test_row_in_another_package_is_never_guessed(self):
        """The review's case: a promoted row in another package (and a node row in a Go task) must not be
        mapped to the task's single oracle file; without its own file it is an error."""
        e = {"oracle_files": ["internal/alpha/alpha_test.go"],
             "oracle_red": ["TestOne", "TestCopy", "#1: the app copy holds"],
             "row_files": {"TestOne": "internal/alpha/alpha_test.go"}}
        with self.assertRaisesRegex(ValueError, "cannot tell which file holds test 'TestCopy'"):
            freeze.checks_for(e)
        # the old verdict shape (no row_files): a node row never lands in a Go file, a promoted row never guessed
        old = {"oracle_files": ["internal/alpha/alpha_test.go"], "oracle_red": ["TestOne", "#1: app"]}
        with self.assertRaisesRegex(ValueError, "#1: app"):
            freeze.checks_for(old)
        old = {"oracle_files": ["internal/alpha/alpha_test.go"], "oracle_red": ["TestOne", "TestCopy"],
               "per_test": {"TestCopy": {"promoted": True}}}
        with self.assertRaisesRegex(ValueError, "TestCopy"):
            freeze.checks_for(old)

    def test_row_file_must_be_laid_over(self):
        e = {"oracle_files": ["internal/alpha/alpha_test.go"], "oracle_red": ["TestOne", "TestCopy"],
             "row_files": {"TestOne": "internal/alpha/alpha_test.go",
                           "TestCopy": "internal/beta/copy_test.go"}}
        with self.assertRaisesRegex(ValueError, "does not lay over"):
            freeze.checks_for(e)
        e["base_pinned_files"] = ["internal/beta/copy_test.go"]
        c = freeze.checks_for(e)
        self.assertIn(("./internal/beta", ("TestCopy",)), {(x.get("package"), tuple(x["tests"])) for x in c})

    def test_scope_support_and_guards(self):
        e = {"oracle_files": ["internal/alpha/alpha_test.go"],
             "oracle_support_files": ["internal/beta/testdata/cases.json"],
             "base_pinned_files": ["internal/beta/copy_test.go", "app/copy.test.cts"],
             "oracle_red": ["TestOne", "TestCopy", "#1: app row"],
             "guard_tests": ["TestOne", "TestKeep"], "base_pass_moved_to_guards": ["TestOld"],
             "row_files": {"TestOne": "internal/alpha/alpha_test.go", "TestKeep": "internal/alpha/alpha_test.go",
                           "TestOld": "internal/alpha/alpha_test.go",
                           "TestCopy": "internal/beta/copy_test.go", "#1: app row": "app/copy.test.cts"},
             "cross_surface_rows": ["TestCopy", "#1: app row"]}
        at_fix, at_base = freeze.overlay_sets(e)
        self.assertEqual(at_fix, ["internal/alpha/alpha_test.go", "internal/beta/testdata/cases.json"])
        self.assertEqual(at_base, ["internal/beta/copy_test.go", "app/copy.test.cts"])
        c = {(x["role"], x["scope"], tuple(sorted(x["tests"]))) for x in freeze.checks_for(e)}
        self.assertIn(("fail_to_pass", "primary", ("TestOne",)), c)
        self.assertIn(("pass_to_pass", "primary", ("TestKeep", "TestOld")), c)   # a red row is never also a guard
        self.assertIn(("fail_to_pass", "cross_surface", ("TestCopy",)), c)
        self.assertIn(("fail_to_pass", "cross_surface", ("#1: app row",)), c)

    def test_an_excluded_row_is_never_a_guard(self):
        e = {"oracle_files": ["internal/x/a_test.go"], "oracle_red": ["TestA"], "guard_tests": ["TestErr", "TestOk"],
             "excluded": {"TestErr": "fails at base by error, not assertion"}}
        self.assertEqual(freeze.rows_for(e), (["TestA"], ["TestOk"]))

    def test_only_cross_surface_red_is_an_error(self):
        e = {"oracle_files": ["internal/x/a_test.go"], "oracle_red": ["TestA"], "cross_surface_rows": ["TestA"]}
        with self.assertRaisesRegex(ValueError, "no primary"):
            freeze.checks_for(e)

    def test_row_present_forms(self):
        t = ('test("plain row", () => {})\n'
             'for (const k of ks) test(`#1: ended ${k} with no receipt`, () => {})\n'
             'for (const k of ks) test("#2: a create that ended " + k + " says so", () => {})\n')
        self.assertTrue(freeze.row_present("node", t, "plain row"))
        self.assertTrue(freeze.row_present("node", t, "#1: ended local_x with no receipt"))
        self.assertTrue(freeze.row_present("node", t, "#2: a create that ended local_y says so"))
        self.assertFalse(freeze.row_present("node", t, "#3: absent"))
        self.assertTrue(freeze.row_present("go", "func TestA(t *testing.T) {}\n", "TestA"))
        self.assertFalse(freeze.row_present("go", "func TestAB(t *testing.T) {}\n", "TestA"))


class OracleBlockTest(unittest.TestCase):
    """oracle_block reads the laid files from a real git repo: fix versions and base-pinned versions."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        g = lambda *a: subprocess.run(["git", "-C", self.d, *a], check=True, capture_output=True, text=True).stdout  # noqa: E731
        g("init", "-q")
        w = lambda p, t: (os.makedirs(os.path.dirname(os.path.join(self.d, p)), exist_ok=True),  # noqa: E731
                          open(os.path.join(self.d, p), "w").write(t))
        w("x/a_test.go", "package x\nfunc TestA(t *testing.T) {}\n")
        w("y/b_test.go", "package y\nfunc TestB(t *testing.T) {}\n")
        g("add", "-A"); g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
        self.base = g("rev-parse", "HEAD").strip()
        w("y/b_test.go", "package y\nfunc TestRenamed(t *testing.T) {}\n")
        w("x/testdata/in.json", "{}\n")
        g("add", "-A"); g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "fix")
        self.fix = g("rev-parse", "HEAD").strip()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.d, ignore_errors=True)

    def entry(self, **kw):
        e = {"parent_sha": self.base, "fix_sha": self.fix, "oracle_files": ["x/a_test.go"],
             "oracle_support_files": ["x/testdata/in.json"], "base_pinned_files": ["y/b_test.go"],
             "oracle_red": ["TestA", "TestB"], "row_files": {"TestA": "x/a_test.go", "TestB": "y/b_test.go"},
             "cross_surface_rows": ["TestB"]}
        e.update(kw)
        return e

    def test_block_and_overlay(self):
        rec = freeze.task_record(self.d, self.entry(), "V1", "k")
        self.assertEqual(rec["oracle"]["files_at_base"], ["y/b_test.go"])
        self.assertIn("y/b_test.go", rec["oracle"]["base_file_sha256"])
        with tempfile.TemporaryDirectory() as tree:
            with mock.patch.object(oracle, "need", return_value=self.d):
                oracle.overlay({}, rec, tree)
            self.assertIn("TestB", open(os.path.join(tree, "y/b_test.go")).read())      # the base version, as proved
            self.assertTrue(os.path.exists(os.path.join(tree, "x/testdata/in.json")))   # support file, new at the fix
        self.assertEqual(rec["oracle_sha256"], freeze.oracle_sha256(rec["oracle"]))

    def test_row_missing_from_its_laid_file(self):
        e = self.entry(base_pinned_files=[], oracle_files=["x/a_test.go", "y/b_test.go"])   # fix version lacks TestB
        with self.assertRaisesRegex(ValueError, "not declared"):
            freeze.task_record(self.d, e, "V1", "k")

    def test_freeze_needs_validation(self):
        out = os.path.join(self.d, "frozen", "m.json")
        st = os.path.join(self.d, "st")
        os.makedirs(st)
        open(os.path.join(st, "k.md"), "w").write("statement\n")
        e = dict(self.entry(), status="verified")
        cfg = {"paths": {"source_repo": self.d}}
        with self.assertRaises(SystemExit):
            freeze.freeze(cfg, {"entries": {"k": e}}, ["k"], st, set(), out, {"tasks": {}})
        digest = freeze.task_record(self.d, e, "V1", "k")["oracle_sha256"]
        old_record = {"tasks": {"k": {"oracle_sha256": digest, "ok": True}}}      # validated before harness hashes
        with self.assertRaisesRegex(SystemExit, "no harness hashes"):
            freeze.freeze(cfg, {"entries": {"k": e}}, ["k"], st, set(), out, old_record)
        from ctsab.common import harness_hashes
        row = {"oracle_sha256": digest, "ok": True, "harness_sha256": harness_hashes(), "prepared_base": "a" * 40}
        freeze.freeze(cfg, {"entries": {"k": e}}, ["k"], st, set(), out, {"tasks": {"k": row}})
        with open(out) as fh:
            man = json.load(fh)
        self.assertEqual(man["tasks"][0]["oracle_sha256"], digest)
        self.assertEqual(man["tasks"][0]["prepared_base"], "a" * 40)


class ScoringTest(unittest.TestCase):
    """Resolved counts primary rows only; cross-surface rows are reported apart."""

    def test_cross_surface_rows_do_not_decide(self):
        task = {"oracle": {"checks": [
            {"kind": "go", "package": "./x", "tests": ["TestA"], "role": "fail_to_pass", "scope": "primary"},
            {"kind": "go", "package": "./y", "tests": ["TestB"], "role": "fail_to_pass", "scope": "cross_surface"}]}}
        out = {"./x": '{"Action":"pass","Test":"TestA"}\n', "./y": '{"Action":"fail","Test":"TestB"}\n'}
        with mock.patch.object(oracle, "run_sandboxed", side_effect=lambda cmd, *a: (0, out[cmd[2]], False)), \
                mock.patch.object(oracle, "box_gate", return_value=(0, "ok")):
            res = oracle.run_checks({}, task, "/nowhere", {}, "/p.sb")
        self.assertEqual((res["resolved"], res["resolved_strict"]), (1, 1))
        self.assertEqual(res["cross_surface"], {"rows": 1, "passed": 0})

    def test_absent_preload_is_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "loader.js"), "w").write("")
            v = oracle._node_options("--require=./loader.js --require=./scripts/gone.cts --enable-source-maps", d)
        self.assertEqual(v, "--require=./loader.js --enable-source-maps")


if __name__ == "__main__":
    unittest.main()
