import unittest

from ctsab import scrub

DIFF = '''diff --git a/docs/architecture/components/lanes/SPEC.md b/docs/architecture/components/lanes/SPEC.md
new file mode 100644
--- /dev/null
+++ b/docs/architecture/components/lanes/SPEC.md
@@ -0,0 +1,2 @@
+| S1 | lane state | owner: store.go |
+Owner: CHANGE S1
diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1,1 +1,2 @@
 # x
+change-through-the-spec notes
diff --git a/internal/lanes/store.go b/internal/lanes/store.go
--- a/internal/lanes/store.go
+++ b/internal/lanes/store.go
@@ -10,6 +10,9 @@ func Load() {
 	x := 1
-	// old path
+	// B12: the one writer of lane state (spec row S31)
+	// keeps the cache warm
 	y := compute(x) // B7 owner
+	url := "http://example.invalid/B12" // fine
+	z := 2 // Owner: REPLACE old helper
 	return
diff --git a/internal/lanes/store_test.go b/internal/lanes/store_test.go
--- a/internal/lanes/store_test.go
+++ b/internal/lanes/store_test.go
@@ -1,3 +1,4 @@
 package lanes
+func TestB12OneWriter(t *testing.T) {}
diff --git a/scripts/run.sh b/scripts/run.sh
--- a/scripts/run.sh
+++ b/scripts/run.sh
@@ -1,2 +1,3 @@
 #!/bin/sh
+# SPEC_OK proof below
 echo "# not a comment"
diff --git a/assets/logo.png b/assets/logo.png
GIT binary patch
literal 1
Ic${f00001

'''


class ScrubTest(unittest.TestCase):
    def setUp(self):
        self.out, self.rep = scrub.scrub(DIFF)

    def test_docs_md_and_binary_dropped(self):
        self.assertNotIn("SPEC.md", self.out)
        self.assertNotIn("README.md", self.out)
        self.assertNotIn("logo.png", self.out)
        self.assertEqual(self.rep["files_dropped"], 2)
        self.assertEqual(self.rep["binary_dropped"], 1)

    def test_marker_comments_removed_code_kept(self):
        self.assertNotIn("B12: the one writer", self.out)
        self.assertNotIn("Owner: REPLACE", self.out)
        self.assertNotIn("SPEC_OK", self.out)
        self.assertIn("// keeps the cache warm", self.out)        # ordinary comment stays
        self.assertIn("y := compute(x)\n", self.out)              # trailing marker comment cut
        self.assertIn("z := 2\n", self.out)
        self.assertIn('url := "http://example.invalid/B12" // fine', self.out)  # string untouched
        self.assertIn('echo "# not a comment"', self.out)
        self.assertIn("-\t// old path", self.out)                 # removed-side ordinary comment stays

    def test_hunk_counts_recomputed(self):
        self.assertIn("@@ -10,4 +10,6 @@ func Load() {", self.out)

    def test_residual_in_code_reported(self):
        kinds = [r["kind"] for r in self.rep["residual"]]
        self.assertIn("row-id-like", kinds)                       # TestB12OneWriter, the URL string
        self.assertEqual(self.rep["residual_markers"], 0)

    def test_both_arms_same_rule(self):
        out2, _ = scrub.scrub(DIFF)
        self.assertEqual(self.out, out2)

    def test_inline_block_comment_before_marker_comment(self):
        # Main run 12-11: an inline /** */ cast before a trailing marker comment raised "scrubber changed code".
        d = ("diff --git a/r.js b/r.js\n--- a/r.js\n+++ b/r.js\n@@ -1,1 +1,1 @@\n"
             "-a || /** @type {W} */ (window).f?.(s); // B3 old\n"
             "+a || /** @type {W} */ (window).g?.(s); // B3 owner\n")
        out, rep = scrub.scrub(d)
        self.assertIn("-a || /** @type {W} */ (window).f?.(s);\n", out)
        self.assertIn("+a || /** @type {W} */ (window).g?.(s);\n", out)
        self.assertNotIn("B3", out)
        self.assertEqual(rep["trailing_removed"], 2)
        self.assertEqual(scrub.scrub_file_text("r.js", "a || /** @type {W} */ (window).g?.(s); // B3 owner\n"),
                         "a || /** @type {W} */ (window).g?.(s);\n")

    def test_file_text(self):
        t = scrub.scrub_file_text("a.go", "x := 1 // S3 row\n// BESIDE note\nkeep()\n")
        self.assertEqual(t, "x := 1\nkeep()\n")


if __name__ == "__main__":
    unittest.main()
