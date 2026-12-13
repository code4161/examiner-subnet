"""Scoring rule: each attack the design review named must lose or earn nothing.
Run from this folder: python3 -I -m unittest discover -s . -p 'test_*.py'"""
import math
import random
import unittest

import scoring as S

GOLD = {"US10961736", "US20200001111", "WO2019104069"}
KNOWN = {"WO2019104069"}
B = S.BASE_RATE


class Rule(unittest.TestCase):
    def test_wire_round_trip(self):
        ans = {"EP4650549": [("US10961736", 0.7), ("WO2015038714", 0.4)]}
        self.assertEqual(S.parse(S.encode(ans)), ans)

    def test_parse_drops_bad_and_duplicates(self):
        got = S.parse("EP1=US10961736:70,US10961736:60,BAD,US1:0,US2:100,US3:x")
        self.assertEqual(got, {"EP1": [("US10961736", 0.7)]})

    def test_cap(self):
        many = ",".join(f"US{10000000 + i}:5" for i in range(40))
        self.assertEqual(len(S.parse("EP1=" + many)["EP1"]), S.MAX_REFS)

    def test_a_find_pays_and_a_miss_costs(self):
        sc = S.score_question([S.Answer("a", [("US10961736", 0.5)]), S.Answer("b", [("US19990000001", 0.5)])], GOLD, KNOWN)
        self.assertAlmostEqual(sc["a"], math.log(0.5 / B))
        self.assertLess(sc["b"], 0)

    def test_known_art_loses(self):
        sc = S.score_question([S.Answer("copier", [("WO2019104069", 0.9)])], GOLD, KNOWN)
        self.assertLess(sc["copier"], 0)

    def test_a_guess_at_the_base_rate_scores_zero_either_way(self):
        for n in ("US10961736", "US19990000001"):
            sc = S.score_question([S.Answer("g", [(n, B)])], GOLD, KNOWN)
            self.assertAlmostEqual(sc["g"], 0.0)

    def test_a_duplicated_answer_splits_instead_of_multiplying(self):
        one = S.score_question([S.Answer("solo", [("US10961736", 0.6)])], GOLD, KNOWN)["solo"]
        farm = S.score_question([S.Answer(f"f{i}", [("US10961736", 0.6)]) for i in range(10)], GOLD, KNOWN)
        self.assertAlmostEqual(sum(farm.values()), one)

    def test_spreading_uninformed_guesses_over_uids_has_no_positive_expectation(self):
        """A farm that lists refs hitting at the base rate, each stated confidently, loses on average;
        stated at the base rate, it earns exactly nothing. Expected score per ref, analytically."""
        for p in (0.05, 0.2, 0.9):
            ev = B * S.ref_score(p, True) + (1 - B) * S.ref_score(p, False)
            self.assertLess(ev, 0, p)
        self.assertAlmostEqual(B * S.ref_score(B, True) + (1 - B) * S.ref_score(B, False), 0.0)

    def test_spray_farm_simulated(self):
        rng = random.Random(7)
        payable = {f"US{i}" for i in range(4)}
        total = 0.0
        for _ in range(500):          # 500 questions, 20 UIDs x 25 refs, each a 2% shot at 90% stated
            for _uid in range(20):
                for _ in range(25):
                    hit = rng.random() < B
                    total += S.ref_score(0.9, hit)
        self.assertLess(total, 0)
        _ = payable

    def test_the_rule_is_proper(self):
        """Stating the true probability maximises expected score."""
        for q in (0.05, 0.2, 0.5):
            ev = lambda p: q * S.ref_score(p, True) + (1 - q) * S.ref_score(p, False)
            best = max((ev(p / 100), p / 100) for p in range(1, 100))[1]
            self.assertAlmostEqual(best, q, places=2)

    def test_debt_is_kept_and_only_the_total_is_floored(self):
        tot = S.totals([(0, {"farm": -5.0, "good": 1.0}), (0, {"farm": 2.0})])
        self.assertEqual(tot, {"farm": -3.0, "good": 1.0})
        w = S.weights(tot, {"farm": 3, "good": 1})
        self.assertEqual(w, {3: 0.0, 1: 1.0})

    def test_scores_follow_the_hotkey_not_the_uid(self):
        """A uid re-registered by a stranger does not inherit the old hotkey's score."""
        w = S.weights({"old_hotkey": 5.0}, {"new_hotkey": 1})
        self.assertEqual(w, {})

    def test_decay(self):
        self.assertAlmostEqual(S.decay(S.HALF_LIFE_DAYS), 0.5)
        tot = S.totals([(S.HALF_LIFE_DAYS, {"a": 2.0})])
        self.assertAlmostEqual(tot["a"], 1.0)


if __name__ == "__main__":
    unittest.main()
