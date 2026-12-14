"""Validator flow without a chain: commit blocks come from (mocked) chain history, one answer per
hotkey and round, early reveals and late commits are dropped, the leak guard voids a question whose
report was mailed before the round closed, and attacks lose.
Run from this folder: python3 -I -m unittest discover -s . -p 'test_*.py'"""
import unittest
from unittest import mock

import protocol as P
import scoring
import validator as V

NUM = "EP4650549"
GOLD = ["US10961736", "US20200001111", "WO2019104069"]
KNOWN = ["WO2019104069"]
RND = 5
START, CLOSE = P.close_block(RND - 1), P.close_block(RND)


def state(kind="live"):
    s = V.load.__wrapped__() if hasattr(V.load, "__wrapped__") else {
        "questions": {}, "rounds": {}, "answers": {}, "seen_reveals": [], "scores": {}, "last_weights_block": 0, "log": []}
    s["rounds"][str(RND)] = dict(questions=[NUM], live=[NUM] if kind == "live" else [],
                                 replay=[NUM] if kind == "replay" else [], posted_block=START, dry=False)
    s["questions"][NUM] = dict(round=RND, kind=kind, open="20261201", priority="20200101", known=KNOWN,
                               divisional=True, family_checked=False, settled=None)
    return s


def revealed(hk, uid, reveal_block, refs, rnd=RND):
    pt = "0x" + P.seal_payload(rnd, scoring.encode({NUM: refs}))
    return dict(hotkey=hk, uid=uid, block=reveal_block, text="", encrypted=False, reveal_round=None,
                revealed=[dict(reveal_block=reveal_block, plaintext=pt)])


class FakeChain:
    """sealed_at answers from a table of (hotkey, reveal_block) -> commit block; block_time maps a
    block to a date: blocks up to CLOSE fall on 2026-12-13, later blocks on 2026-12-14."""
    def __init__(self, commits):
        self.commits = commits

    def sealed_at(self, sub, netuid, hk, rb):
        cb = self.commits.get((hk, rb))
        return None if cb is None else dict(commit_block=cb, reveal_round=1, sealed=True)

    def block_time(self, sub, block):
        return 1797120000 if block <= CLOSE else 1797206400   # 2026-12-13 / 2026-12-14 UTC


def run_collect(s, commits, reveals):
    fc = FakeChain(commits)
    with mock.patch.object(V.chain, "sealed_at", fc.sealed_at), mock.patch.object(V.chain, "block_time", fc.block_time):
        V.collect(s, None, 708, reveals)
    return fc


def settle(s, mailed, at=None):
    fc = FakeChain({})
    st = dict(a3_date="20270115", mailed=mailed, search_completed=None, gold=GOLD, citations=[])
    with mock.patch.object(V.epo, "settlement", return_value=st), mock.patch.object(V.chain, "block_time", fc.block_time):
        V.settle(s, None, at if at is not None else CLOSE + P.REVEAL_GRACE_BLOCKS + 1)


class Flow(unittest.TestCase):
    def test_round_scores_finder_copier_and_late(self):
        s = state()
        run_collect(s, {("A", CLOSE + 2): START + 100, ("C", CLOSE + 2): START + 200, ("D", CLOSE + 2): CLOSE - 5},
                    [revealed("A", 1, CLOSE + 2, [("US10961736", 0.5)]),
                     revealed("C", 3, CLOSE + 2, [("WO2019104069", 0.9)]),     # copies known art
                     revealed("D", 4, CLOSE + 2, [("US20200001111", 0.9)])])   # committed after the close
        self.assertEqual(sorted(a["hotkey"] for a in s["answers"].values()), ["A", "C"])
        settle(s, mailed="20261220")
        self.assertGreater(s["scores"][NUM]["A"], 0)
        self.assertLess(s["scores"][NUM]["C"], 0)
        self.assertEqual(s["questions"][NUM]["settled"]["payable"], ["US10961736", "US20200001111"])

    def test_commit_block_comes_from_chain_history_not_from_watching(self):
        """No pass ever saw A's commitment sealed; the chain's history still gives its commit block."""
        s = state()
        run_collect(s, {("A", CLOSE + 2): START + 100}, [revealed("A", 1, CLOSE + 2, [("US10961736", 0.5)])])
        self.assertEqual(s["answers"][f"A|{RND}"]["commit_block"], START + 100)

    def test_early_reveals_cannot_add_answer_sets(self):
        s = state()
        run_collect(s, {("A", START + 50): START + 10, ("A", START + 90): START + 60, ("A", CLOSE + 2): START + 100},
                    [dict(hotkey="A", uid=1, block=0, text="", encrypted=False, reveal_round=None, revealed=[
                        revealed("A", 1, START + 50, [("US1", 0.5)])["revealed"][0],
                        revealed("A", 1, START + 90, [("US2", 0.5)])["revealed"][0],
                        revealed("A", 1, CLOSE + 2, [("US10961736", 0.5)])["revealed"][0]])])
        self.assertEqual(len(s["answers"]), 1)
        self.assertEqual(s["answers"][f"A|{RND}"]["answers"][NUM], [("US10961736", 0.5)])

    def test_reveal_with_no_sealed_commitment_is_dropped(self):
        s = state()
        run_collect(s, {}, [revealed("A", 1, CLOSE + 2, [("US10961736", 0.5)])])
        self.assertEqual(s["answers"], {})

    def test_reveal_is_read_once(self):
        s = state()
        r = revealed("A", 1, CLOSE + 2, [("US10961736", 0.5)])
        run_collect(s, {("A", CLOSE + 2): START + 50}, [r])
        run_collect(s, {("A", CLOSE + 2): START + 50}, [r])
        self.assertEqual(len(s["answers"]), 1)

    def test_garbage_reveal_is_logged_not_scored(self):
        s = state()
        bad = dict(hotkey="E", uid=9, block=1, text="", encrypted=False, reveal_round=None,
                   revealed=[dict(reveal_block=CLOSE, plaintext="0xdeadbeef")])
        run_collect(s, {}, [bad])
        self.assertEqual(s["answers"], {})
        self.assertIn("unreadable", s["log"][-1])

    def test_leak_guard_voids_a_question_mailed_before_the_close(self):
        s = state()
        run_collect(s, {("A", CLOSE + 2): START + 100}, [revealed("A", 1, CLOSE + 2, [("US10961736", 0.5)])])
        settle(s, mailed="20261209")     # mailed before the round closed (2026-12-13)
        self.assertEqual(s["scores"][NUM], {})
        self.assertIn("public", s["questions"][NUM]["settled"]["void"])

    def test_no_settlement_before_the_reveals_can_land(self):
        """Round 1201: settled at the first pass after the close, before any reveal was on chain."""
        s = state("replay")
        settle(s, mailed="20200101", at=CLOSE + 10)
        self.assertIsNone(s["questions"][NUM]["settled"])
        self.assertNotIn(NUM, s["scores"])
        run_collect(s, {("A", CLOSE + 8): START + 100}, [revealed("A", 1, CLOSE + 8, [("US10961736", 0.5)])])
        settle(s, mailed="20200101")
        self.assertGreater(s["scores"][NUM]["A"], 0)

    def test_miner_waits_for_its_previous_reveal_before_sealing(self):
        import miner
        self.assertFalse(miner.may_seal(RND, START + 10))
        self.assertTrue(miner.may_seal(RND, START + P.REVEAL_GRACE_BLOCKS))

    def test_replay_is_not_voided_and_is_labelled(self):
        s = state("replay")
        run_collect(s, {("A", CLOSE + 2): START + 100}, [revealed("A", 1, CLOSE + 2, [("US10961736", 0.5)])])
        settle(s, mailed="20200101")
        self.assertGreater(s["scores"][NUM]["A"], 0)
        self.assertEqual(V.current_totals(s, "live", __import__("datetime").date(2027, 1, 20)), {})

    def test_questions_text_round_trip(self):
        t = P.questions_text(7, ["EP4812345", "EP4812346"], ["EP4012345"])
        self.assertEqual(P.parse_questions(t), (7, ["EP4812345", "EP4812346"], ["EP4012345"]))
        self.assertLessEqual(len(P.questions_text(7, ["EP4812345"] * 4, ["EP4012345"] * 4).encode()), 128)


if __name__ == "__main__":
    unittest.main()
