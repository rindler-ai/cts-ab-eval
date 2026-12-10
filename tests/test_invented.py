"""bin/invented-strings on a synthetic repo: the hidden support, fixture and data files are scanned,
not only the test files, and each token names the file that holds it and whether that file is an
expected-output fixture."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from ctsab import invented

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@localhost", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}

BASE_GO = """package widget

import "fmt"

// Label names a widget.
func Label(n int) string { return fmt.Sprintf("count %d", n) }
"""

FIX_GO = BASE_GO + """
// Stats is what a relabel reports.
type Stats struct {
	RelabelCount int `json:"relabel_count"`
}

// Relabel gives a widget its new label.
func Relabel(w string) string {
	note := "plain widget"
	_ = note
	return fmt.Sprintf("%s: widget relabelled after %d tries", w, 3)
}
"""

BASE_TEST = """package widget

import "testing"

func TestLabel(t *testing.T) {
	if Label(1) != "count 1" {
		t.Fatal("label")
	}
}
"""

FIX_TEST = BASE_TEST + """
func TestRelabel(t *testing.T) {
	want, _ := os.ReadFile("testdata/relabel.golden")
	if got := Relabel("w1"); got+"\\n" != string(want) {
		t.Fatal(got)
	}
	if !strings.Contains(Relabel("w2"), "widget relabelled") {
		t.Fatal("no note")
	}
}

func TestStats(t *testing.T) {
	in, _ := os.ReadFile("testdata/stats_in.json")
	_ = in
}
"""


class InventedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = os.path.realpath(tempfile.mkdtemp(prefix="ctsab-inv-"))
        src = cls.src = os.path.join(cls.d, "src")
        env = dict(os.environ, **GIT_ENV)
        g = lambda *a: subprocess.run(["git", "-C", src, *a], check=True, capture_output=True, text=True,  # noqa: E731
                                      env=env).stdout.strip()

        def w(rel, text):
            p = os.path.join(src, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write(text)
        os.makedirs(src)
        g("init", "-q", "-b", "main")
        w("widget/label.go", BASE_GO)
        w("widget/label_test.go", BASE_TEST)
        w("widget/testdata/in.json", '{"name": "plain widget"}\n')
        w("widget/testdata/legacy.txt", "plain widget, kept as it was\n")
        g("add", "-A")
        g("commit", "-q", "-m", "base")
        cls.base = g("rev-parse", "HEAD")
        w("widget/label.go", FIX_GO)
        w("widget/label_test.go", FIX_TEST)
        w("widget/testdata/relabel.golden", "w1: widget relabelled after 3 tries\n")
        w("widget/testdata/stats_in.json", '{"relabel_count": 2, "name": "plain widget"}\n')
        w("widget/testdata/legacy.txt", "plain widget, changed at the fix\n")
        g("add", "-A")
        g("commit", "-q", "-m", "fix")
        cls.fix = g("rev-parse", "HEAD")
        cls.entry = {
            "status": "verified", "parent_sha": cls.base, "fix_sha": cls.fix,
            "oracle_files": ["widget/label_test.go"],
            "oracle_support_files": ["widget/testdata/relabel.golden", "widget/testdata/stats_in.json"],
            "base_pinned_files": ["widget/testdata/legacy.txt"],
            "oracle_red": ["TestRelabel", "TestStats"], "guard_tests": ["TestLabel"],
            "row_files": {"TestRelabel": "widget/label_test.go", "TestStats": "widget/label_test.go",
                          "TestLabel": "widget/label_test.go"},
        }

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def tok(self, res, token):
        return next((t for t in res["tokens"] if t["token"] == token), None)

    def test_support_files_are_scanned(self):
        res = invented.scan(self.src, self.entry, None)
        # a string the product now prints, pinned by the hidden golden file (not by any test literal)
        t = self.tok(res, "widget relabelled after")
        self.assertIsNotNone(t, [x["token"] for x in res["tokens"]])
        self.assertEqual(t["files"], ["widget/testdata/relabel.golden"])
        self.assertEqual(t["holders"], [{"file": "widget/testdata/relabel.golden", "at": "fix",
                                         "test_file": False, "expected_output": True}])
        self.assertTrue(t["in_expected_output"])
        self.assertEqual(t["rows"], ["TestRelabel"])            # the row that reads the file
        self.assertIn("widget relabelled after", res["flagged"])
        # a made-up key the hidden input fixture feeds the product
        t = self.tok(res, "relabel_count")
        self.assertIsNotNone(t)
        self.assertEqual(t["kind"], "identifier")
        self.assertEqual([h["file"] for h in t["holders"]], ["widget/testdata/stats_in.json"])
        self.assertFalse(t["in_expected_output"])
        self.assertEqual(t["in_primary_red"], ["TestStats"])
        self.assertIn("relabel_count", res["flagged"])
        # the test-file path still works as before: a literal of the row, held by the test file
        t = self.tok(res, "widget relabelled")
        self.assertEqual(t["rows"], ["TestRelabel"])
        self.assertEqual(t["holders"][0], {"file": "widget/label_test.go", "at": "fix", "test_file": True,
                                           "expected_output": False})
        # strings the base already holds are never reported
        self.assertIsNone(self.tok(res, "plain widget"))

    def test_every_laid_file_is_listed(self):
        res = invented.scan(self.src, self.entry, None)
        by = {s["file"]: s for s in res["files_scanned"]}
        self.assertEqual(set(by), {"widget/label_test.go", "widget/testdata/relabel.golden",
                                   "widget/testdata/stats_in.json", "widget/testdata/legacy.txt"})
        self.assertTrue(by["widget/testdata/relabel.golden"]["expected_output"])
        self.assertFalse(by["widget/testdata/stats_in.json"]["expected_output"])
        self.assertEqual(by["widget/testdata/legacy.txt"]["at"], "base")
        self.assertEqual(by["widget/testdata/legacy.txt"]["tokens"], 0)
        self.assertTrue(by["widget/label_test.go"]["test_file"])

    def test_stated_tokens_are_not_flagged(self):
        res = invented.scan(self.src, self.entry, "Relabelling should say 'widget relabelled after' N tries; "
                            "the stats carry a relabel count. The note reads widget relabelled.")
        self.assertTrue(res["inputs"])
        self.assertTrue(self.tok(res, "widget relabelled after")["stated"])
        self.assertTrue(self.tok(res, "relabel_count")["stated"])
        self.assertNotIn("widget relabelled after", res["flagged"])
        self.assertNotIn("relabel_count", res["flagged"])

    def test_expected_output_names(self):
        tests = {"x/a_test.go": 'want := read("testdata/case7.txt")\nin := read("testdata/in7.txt")\n'}
        why = invented.expected_output_why
        self.assertEqual(why("x/testdata/a.golden", {}), "name")
        self.assertEqual(why("x/testdata/expected/a.json", {}), "name")
        self.assertEqual(why("app/__snapshots__/a.test.ts.snap", {}), "name")
        self.assertEqual(why("x/testdata/run.out", {}), "name")
        self.assertIsNone(why("x/testdata/in7.txt", tests))
        self.assertEqual(why("x/testdata/case7.txt", tests), "read as an expected value in x/a_test.go")
        self.assertIsNone(why("internal/snapshot/testdata/in.json", {}), "a package name alone is not enough")

    def test_cli_writes_the_record(self):
        cfg = os.path.join(self.d, "cfg.json")
        ver = os.path.join(self.d, "verdicts.json")
        out = os.path.join(self.d, "out.json")
        for path, obj in ((cfg, {"paths": {"source_repo": self.src}}), (ver, {"entries": {"k1": self.entry}})):
            with open(path, "w") as fh:
                json.dump(obj, fh)
        rc = invented.main(["--config", cfg, "--verdicts", ver, "--keys", "k1", "--out", out])
        self.assertEqual(rc, 1)
        with open(out) as fh:
            rec = json.load(fh)["k1"]
        self.assertIn("files_scanned", rec)
        self.assertIn("widget relabelled after", rec["flagged"])


if __name__ == "__main__":
    unittest.main()
