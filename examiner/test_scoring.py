"""Planted cases for scoring.py: each attack the mechanism claims to stop must earn no more than
honest search. Run from this folder: python3 -I -m unittest discover -s . -p 'test_*.py'"""
import unittest

from scoring import Answer, encode, parse, score_question, weights

GOLD = {"US20200222457", "WO2019104069", "EP2543398"}


class Scoring(unittest.TestCase):
    def test_copying_known_art_pays_nothing(self):
        known = {"US20200222457", "WO2019104069"}
        copier = Answer(1, 100, [("US20200222457", 0.9), ("WO2019104069", 0.9)])
        self.assertEqual(score_question([copier], GOLD, known)[1], 0.0)

    def test_first_finder_takes_the_reference(self):
        s = score_question([Answer(1, 100, [("EP2543398", 0.6)]), Answer(2, 140, [("EP2543398", 0.6)])], GOLD, set())
        self.assertEqual((s[1], s[2]), (1.0, 0.0))

    def test_same_block_splits(self):
        s = score_question([Answer(1, 100, [("EP2543398", 0.6)]), Answer(2, 100, [("EP2543398", 0.6)])], GOLD, set())
        self.assertEqual((s[1], s[2]), (0.5, 0.5))

    def test_a_farm_shares_one_reward(self):
        farm = [Answer(10 + i, 100, [("EP2543398", 0.6), ("US19990000001", 0.9)]) for i in range(9)]
        s = score_question(farm, GOLD, set())
        self.assertAlmostEqual(sum(s.values()), 1.0)

    def test_spam_earns_nothing(self):
        spam = Answer(1, 100, [(f"US2020000{i:04d}", 0.95) for i in range(10)])
        self.assertEqual(score_question([spam], GOLD, set())[1], 0.0)

    def test_independent_finds_add_up(self):
        s = score_question([Answer(1, 100, [("EP2543398", 0.5)]), Answer(2, 100, [("WO2019104069", 0.5)])], GOLD, set())
        self.assertEqual((s[1], s[2]), (1.0, 1.0))

    def test_wire_format_round_trip_and_garbage(self):
        text = encode({"EP4799794": [("US2021123146", 0.8), ("WO2023177298A1", 0.4)]})
        back = parse(text + ";EP1=bad,US1:abc,US2:0,US3:100")
        self.assertEqual(back["EP4799794"], [("US20210123146", 0.8), ("WO2023177298", 0.4)])
        self.assertEqual(back["EP1"], [])

    def test_weights_normalise_and_zero_stays_zero(self):
        self.assertEqual(weights([], [1, 2]), {1: 0.0, 2: 0.0})
        w = weights([{1: 1.0, 2: 3.0}], [1, 2, 3])
        self.assertAlmostEqual(w[2], 0.75)
        self.assertEqual(w[3], 0.0)


if __name__ == "__main__":
    unittest.main()
