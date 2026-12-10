import itertools
import math
import random
import unittest

from ctsab import analysis, stats


class StatsTest(unittest.TestCase):
    def test_t_quantiles_match_tables(self):
        for df, want in ((1, 12.7062), (5, 2.5706), (10, 2.2281), (19, 2.0930), (29, 2.0452), (100, 1.9840)):
            self.assertAlmostEqual(stats.t_quantile(0.975, df), want, places=3)

    def test_sign_flip_exact_matches_brute_force(self):
        rng = random.Random(1)
        for _ in range(20):
            n = rng.randint(1, 12)
            d = [rng.choice([-1, 0, 1, 0.5, -0.5]) for _ in range(n)]
            obs = abs(sum(d))
            hits = sum(abs(sum(s * x for s, x in zip(signs, d))) >= obs - 1e-12
                       for signs in itertools.product([1, -1], repeat=n))
            self.assertAlmostEqual(stats.sign_flip_p(d)["p"], hits / 2 ** n, places=12)

    def test_sign_flip_real_values_enumerates(self):
        d = [0.31, -0.12, 0.44, 0.05, 0.2]
        r = stats.sign_flip_p(d)
        self.assertTrue(r["method"].startswith("exact (enumeration)"))
        obs = abs(sum(d))
        hits = sum(abs(sum(s * x for s, x in zip(signs, d))) >= obs - 1e-12 for signs in itertools.product([1, -1], repeat=5))
        self.assertAlmostEqual(r["p"], hits / 32)

    def test_holm(self):
        adj = stats.holm({"a": 0.01, "b": 0.04, "c": 0.03})
        self.assertAlmostEqual(adj["a"], 0.03)
        self.assertAlmostEqual(adj["c"], 0.06)
        self.assertAlmostEqual(adj["b"], 0.06)   # monotone: max(0.06, 0.04)

    def test_wilson(self):
        lo, hi = stats.wilson(8, 10)
        self.assertAlmostEqual(lo, 0.4902, places=3)
        self.assertAlmostEqual(hi, 0.9433, places=3)

    def test_newcombe_properties(self):
        r = stats.newcombe_paired(8, 5, 2, 5)
        self.assertAlmostEqual(r["diff"], 0.15)
        self.assertLess(r["lo"], 0.15)
        self.assertGreater(r["hi"], 0.15)
        s = stats.newcombe_paired(8, 3, 3, 6)
        self.assertAlmostEqual(s["diff"], 0.0)
        self.assertAlmostEqual(-s["lo"], s["hi"], places=9)  # symmetric when b == c

    def test_mcnemar(self):
        self.assertAlmostEqual(stats.mcnemar_exact(0, 6), 2 / 64)
        self.assertEqual(stats.mcnemar_exact(3, 3), 1.0)

    def test_kappa(self):
        self.assertAlmostEqual(stats.cohen_kappa([1, 1, 0, 0], [1, 1, 0, 0]), 1.0)
        self.assertAlmostEqual(stats.cohen_kappa([1, 0, 1, 0], [0, 1, 0, 1]), -1.0)
        self.assertAlmostEqual(stats.weighted_kappa([5, 6, 7], [5, 6, 7]), 1.0)


class DecisionRuleTest(unittest.TestCase):
    def test_classes(self):
        c = analysis.classify
        self.assertEqual(c({"lo": 1.0, "hi": 40.0}), "YES")
        self.assertEqual(c({"lo": -30.0, "hi": -2.0}), "HARM")
        self.assertEqual(c({"lo": -10.0, "hi": 19.9}), "NO LARGE BENEFIT")
        self.assertEqual(c({"lo": -10.0, "hi": 20.0}), "INCONCLUSIVE")
        self.assertEqual(c({"lo": 0.0, "hi": 25.0}), "INCONCLUSIVE")

    def _rows(self, pairs):
        rows, key = [], {"runs": {}}
        for i, (on, off) in enumerate(pairs):
            for arm, res in (("ON", on), ("OFF", off)):
                rid = f"{arm[:2].lower()}{i:04d}"
                rows.append({"run_id": rid, "task": f"T{i:02d}", "stratum": "", "resolved": res, "resolved_strict": res,
                             "missing_symbol": 0, "leak_hit": 0, "pause_hit": 0, "infra_dropped": 0,
                             "false_completion": 0, "p2p_regression": 0, "wall_hit": 0,
                             "tokens_processed": 50_000_000 if arm == "OFF" else 70_000_000,
                             "readiness_1": 6, "readiness_2": 6, "two_places_1": 0, "two_places_2": 0,
                             "guess_1": "cant_tell", "guess_2": "cant_tell"})
                key["runs"][rid] = {"task": f"T{i:02d}", "arm": arm}
        return rows, key

    def test_all_concordant_is_no_large_benefit(self):
        rows, key = self._rows([(1, 1)] * 10 + [(0, 0)] * 10)
        rep = analysis.analyze(rows, key)
        self.assertEqual(rep["primary"]["class"], "NO LARGE BENEFIT")
        self.assertEqual(rep["primary"]["mean"], 0.0)
        self.assertTrue(rep["fleet_rule"]["triggered"])      # 1.4x tokens per resolved, not YES

    def test_strong_effect_is_yes_and_rule_not_triggered(self):
        rows, key = self._rows([(1, 0)] * 12 + [(1, 1)] * 8)
        rep = analysis.analyze(rows, key)
        self.assertEqual(rep["primary"]["class"], "YES")
        self.assertFalse(rep["fleet_rule"]["triggered"])
        self.assertAlmostEqual(rep["primary"]["p_sign_flip"], 2 / 2 ** 12)

    def test_dropped_task_leaves_both_arms(self):
        rows, key = self._rows([(1, 0)] * 3)
        rows = [r for r in rows if not (r["task"] == "T01" and key["runs"][r["run_id"]]["arm"] == "OFF")]
        rep = analysis.analyze(rows, key)
        self.assertEqual(rep["dropped_tasks"], ["T01"])
        self.assertEqual(rep["n_tasks"], 2)

    def test_leak_hit_pairs_excluded_in_sensitivity(self):
        rows, key = self._rows([(1, 0)] * 4)
        for r in rows:
            r["leak_hit"] = int(key["runs"][r["run_id"]]["arm"] == "OFF")
        rep = analysis.analyze(rows, key)
        self.assertEqual(rep["descriptive"]["leak_hits_off"], 4)
        self.assertEqual(rep["sensitivity"]["leak_or_pause_out"]["n_tasks"], 0)


if __name__ == "__main__":
    unittest.main()
