import unittest

from ctsab import statements as S


class TestStatementCheck(unittest.TestCase):
    def setUp(self):
        self.forb = {"files": ["widget_cache.go", "widget_cache"], "idents": ["widgetCache", "ShelfRow"],
                     "test_ids": ["TestWidgetKeepsItsLabel"], "test_titles": ["a closed drawer keeps the label it had"],
                     "changed_files": []}
        self.pats = S.method_patterns()
        self.body = " ".join(["word"] * 90)

    def test_identifier_shapes(self):
        self.assertTrue(S.looks_like_identifier("widgetCache"))
        self.assertTrue(S.looks_like_identifier("widget_cache"))
        self.assertTrue(S.looks_like_identifier("HTTPServer"))
        self.assertFalse(S.looks_like_identifier("census"))
        self.assertFalse(S.looks_like_identifier("JavaScript"))

    def test_clean_statement_passes(self):
        self.assertTrue(S.check_statement("The shelf shows the wrong label. " + self.body, self.forb, [], self.pats)["ok"])

    def test_rejects_identifier_file_title_and_method_words(self):
        for bad in ("Fix widgetCache so", "In widget_cache.go the", "A closed drawer keeps the label it had here",
                    "Update the SPEC.md first", "Add a spec row"):
            chk = S.check_statement(bad + " " + self.body, self.forb, [], self.pats)
            self.assertFalse(chk["ok"], bad)

    def test_identifier_inside_a_word_is_not_a_hit(self):
        chk = S.check_statement("the xwidgetCachey thing " + self.body, self.forb, [], self.pats)
        self.assertEqual(chk["hits"], [])

    def test_required_phrase_must_be_verbatim_and_is_exempt(self):
        req = ["No clear answer came back, so ShelfRow may exist"]
        self.assertFalse(S.check_statement(self.body, self.forb, req, self.pats)["ok"])
        ok = S.check_statement("Show `" + req[0] + "`. " + self.body, self.forb, req, self.pats)
        self.assertTrue(ok["ok"], ok)

    def test_length_bounds(self):
        self.assertFalse(S.check_statement("too short", self.forb, [], self.pats)["ok"])


if __name__ == "__main__":
    unittest.main()
