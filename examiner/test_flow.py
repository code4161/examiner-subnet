"""Validator flow without a chain: sealed commits are tracked, reveals are matched to their commit
blocks, a late answer is dropped, the copier earns zero and the first finder takes the find.
Run from this folder: python3 -I -m unittest discover -s . -p 'test_*.py'"""
import unittest
from unittest import mock

import protocol as P
import scoring
import validator as V

NUM = "EP4650549"
GOLD = ["US10961736", "US20200001111", "WO2019104069"]
KNOWN = ["WO2019104069"]


def state():
    s = {"questions": {}, "rounds": {}, "sealed": {}, "answers": [], "seen_reveals": [], "scores": {},
         "last_weights_block": 0, "log": []}
    s["rounds"]["5"] = dict(questions=[NUM], posted_block=5 * P.ROUND_BLOCKS, dry=False)
    s["questions"][NUM] = dict(round=5, priority="20200101", known=KNOWN, divisional=True, settled=None)
    return s


def sealed(hk, uid, block):
    return dict(hotkey=hk, uid=uid, block=block, text="", encrypted=True, reveal_round=1, revealed=[])


def revealed(hk, uid, reveal_block, refs):
    pt = "0x" + P.seal_payload(5, scoring.encode({NUM: refs}))
    return dict(hotkey=hk, uid=uid, block=reveal_block, text="", encrypted=False, reveal_round=None,
                revealed=[dict(reveal_block=reveal_block, plaintext=pt)])


class Flow(unittest.TestCase):
    def test_round(self):
        s = state()
        start, close = 5 * P.ROUND_BLOCKS, P.close_block(5)
        V.watch_and_collect(s, [sealed("A", 1, start + 100), sealed("B", 2, start + 300),
                                sealed("C", 3, start + 200), sealed("D", 4, close - 5)])
        V.watch_and_collect(s, [
            revealed("A", 1, close + 2, [("US10961736", 0.7), ("US19990000001", 0.2)]),   # finder, first
            revealed("B", 2, close + 2, [("US10961736", 0.7)]),                           # same find, later
            revealed("C", 3, close + 2, [("WO2019104069", 0.9)]),                         # copier of known art
            revealed("D", 4, close + 2, [("US20200001111", 0.9)]),                        # committed after the close
        ])
        self.assertEqual({a["uid"]: a["commit_block"] for a in s["answers"]}, {1: start + 100, 2: start + 300, 3: start + 200})
        with mock.patch.object(V.epo, "settlement", return_value=dict(a3_date="20261230", gold=GOLD, citations=[])):
            V.settle(s)
        self.assertEqual(s["scores"][NUM], {"1": 1.0, "2": 0.0, "3": 0.0})
        self.assertEqual(s["questions"][NUM]["settled"]["payable"], ["US10961736", "US20200001111"])

    def test_reveal_is_read_once(self):
        s = state()
        V.watch_and_collect(s, [sealed("A", 1, 5 * P.ROUND_BLOCKS + 50)])
        r = revealed("A", 1, P.close_block(5) + 2, [("US10961736", 0.7)])
        V.watch_and_collect(s, [r]); V.watch_and_collect(s, [r])
        self.assertEqual(len(s["answers"]), 1)

    def test_reveal_never_seen_sealed_counts_as_late(self):
        s = state()
        V.watch_and_collect(s, [revealed("A", 1, P.close_block(5) + 2, [("US10961736", 0.7)])])
        self.assertEqual(s["answers"], [])

    def test_garbage_reveal_is_logged_not_scored(self):
        s = state()
        bad = dict(hotkey="E", uid=9, block=1, text="", encrypted=False, reveal_round=None,
                   revealed=[dict(reveal_block=P.close_block(5), plaintext="0xdeadbeef")])
        V.watch_and_collect(s, [bad])
        self.assertEqual(s["answers"], [])
        self.assertIn("unreadable", s["log"][-1])


if __name__ == "__main__":
    unittest.main()
