import json
import os
import tempfile
import unittest

from ctsab import graders
from tests.test_scrub import DIFF


class GraderTest(unittest.TestCase):
    def test_packet_has_no_markers_and_no_dropped_files(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "internal/lanes"))
            with open(os.path.join(d, "internal/lanes/store.go"), "w") as fh:
                fh.write("package lanes\n// Owner: CHANGE S1\nfunc Load() {}\n")
            os.makedirs(os.path.join(d, "docs"))
            with open(os.path.join(d, "docs/SPEC.md"), "w") as fh:
                fh.write("| S1 | x |\n")
            packet, rep = graders.build_packet("The lane list shows twice.", DIFF, d)
        self.assertIn("=== TASK ===", packet)
        self.assertIn("func Load() {}", packet)
        self.assertNotIn("Owner: CHANGE", packet)
        self.assertNotIn("SPEC.md", packet)
        self.assertNotIn("docs/", packet)
        self.assertEqual(rep["files_in_packet"], 1)

    def test_packet_cap(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "big.go"), "w") as fh:
                fh.write("".join(f"var x{i} = {i}\n" for i in range(20000)))
            packet, rep = graders.build_packet("t", "", d, max_chars=20_000)
        self.assertLessEqual(len(packet), 20_100)
        self.assertGreater(rep["trims"], 0)

    def test_parse_and_validate(self):
        txt = 'Thinking {"not": "this"} done.\n{"readiness": 7, "addresses_task": "yes", "main_problems": ["a {b}"], "reason": "r", "arm_guess": "not_given", "arm_guess_confidence": 0.4}'
        ans = graders.validate("readiness", graders.parse_answer(txt))
        self.assertEqual(ans["readiness"], 7)
        self.assertIsNone(graders.validate("readiness", {"readiness": 11}))
        tp = graders.validate("two-places", {"two_places": "yes", "arm_guess": "weird"})
        self.assertEqual(tp["arm_guess"], "cant_tell")
        self.assertIsNone(graders.validate("two-places", {"two_places": "maybe"}))

    def test_prompts_are_method_neutral(self):
        root = os.path.join(os.path.dirname(__file__), "..", "graders")
        for f in ("readiness.md", "two-places.md"):
            t = open(os.path.join(root, f)).read().lower()
            for word in ("spec", "owner", "beside", "skill", "experiment", "change-through"):
                self.assertNotIn(word, t, f"{f} contains {word}")
            self.assertIn("{packet}", t)

    def test_gate(self):
        with tempfile.TemporaryDirectory() as d:
            items = []
            for i, (gold, a1, a2) in enumerate([("yes", "yes", "yes"), ("no", "no", "no"), ("no", "no", "no"), ("yes", "yes", "yes")]):
                od = os.path.join(d, f"i{i}")
                os.makedirs(od)
                json.dump({"two_places": a1}, open(os.path.join(od, "two-places-1.json"), "w"))
                json.dump({"two_places": a2}, open(os.path.join(od, "two-places-2.json"), "w"))
                items.append({"id": i, "dir": od, "gold_two_places": gold})
            for kind, score in (("real", 8), ("noop", 1)):
                od = os.path.join(d, kind)
                os.makedirs(od)
                for r in (1, 2):
                    json.dump({"readiness": score}, open(os.path.join(od, f"readiness-{r}.json"), "w"))
                items.append({"id": kind, "dir": od, "pair": "P1", "kind": kind})
            p = os.path.join(d, "items.json")
            json.dump(items, open(p, "w"))
            self.assertEqual(graders.main_gate(["--items", p]), 0)


if __name__ == "__main__":
    unittest.main()
