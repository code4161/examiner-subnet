"""Examiner validator and question publisher (the subnet owner runs both).

Each pass:
  1. publish  at a round's start, post QUESTIONS_PER_ROUND open applications (A2 with no A3)
              from the owner hotkey, recording the known art at that moment
  2. watch    record every sealed commitment's commit block while it is still sealed
  3. collect  decode revealed answers, match each to its commit block, drop late ones
  4. settle   when the examiner's report (A3) appears, score the question (scoring.score_question)
  5. weights  set weights from all settled scores; with none yet, all weight to the owner uid

State is one JSON file (STATE). Usage:
  python -I validator.py --netuid N [--publish] [--once] [--dry]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chain  # noqa: E402
import epo  # noqa: E402
import protocol as P  # noqa: E402
import scoring  # noqa: E402

STATE = Path(os.environ.get("EXAMINER_STATE", Path(__file__).resolve().parent / ".state" / "validator.json"))
OWNER_HOTKEY = os.environ.get("EXAMINER_OWNER_HOTKEY_NAME", "owner")
WEIGHT_EVERY = int(os.environ.get("EXAMINER_WEIGHT_EVERY", "360"))
POLL_SECONDS = int(os.environ.get("EXAMINER_POLL_SECONDS", "120"))
# Applications published this many days ago are the likeliest to settle soon (A3 median 70 days).
PICK_AGE_DAYS = (int(os.environ.get("EXAMINER_PICK_MIN_DAYS", "45")), int(os.environ.get("EXAMINER_PICK_MAX_DAYS", "75")))


def load() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"questions": {}, "rounds": {}, "sealed": {}, "answers": [], "seen_reveals": [], "scores": {},
            "last_weights_block": 0, "log": []}


def save(s: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1))
    tmp.replace(STATE)


def note(s: dict, msg: str) -> None:
    line = f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} {msg}"
    print(line, flush=True)
    s["log"] = (s["log"] + [line])[-500:]


def pick_questions(s: dict, rnd: int) -> list[str]:
    today = dt.date.today()
    since, until = today - dt.timedelta(days=PICK_AGE_DAYS[1]), today - dt.timedelta(days=PICK_AGE_DAYS[0])
    # Direct filings first; divisionals only when the direct pool runs dry (their parent's
    # citations are known art, so they pay only for what the examiner adds).
    pool = [n for n in epo.open_questions(since, until, limit=4 * P.QUESTIONS_PER_ROUND) if n not in s["questions"]]
    if len(pool) < P.QUESTIONS_PER_ROUND:
        pool += [n for n in epo.open_questions(since, until, limit=4 * P.QUESTIONS_PER_ROUND, direct_only=False)
                 if n not in s["questions"] and n not in pool]
    random.Random(rnd).shuffle(pool)
    picked = []
    for n in pool:
        q = epo.question(n)
        if q and q["priority"]:
            s["questions"][n] = dict(round=rnd, priority=q["priority"], known=q["known"],
                                     divisional=bool(q["parents"]), settled=None)
            picked.append(n)
        if len(picked) >= P.QUESTIONS_PER_ROUND:
            break
    return picked


def publish(s, sub, netuid, block, dry):
    rnd = P.round_of(block)
    if str(rnd) in s["rounds"]:
        return
    nums = pick_questions(s, rnd)
    if not nums:
        note(s, f"round {rnd}: no open application found to ask")
        return
    res = chain.post_plain(sub, chain.wallet(OWNER_HOTKEY), netuid, P.questions_text(rnd, nums), dry=dry)
    s["rounds"][str(rnd)] = dict(questions=nums, posted_block=block, dry=dry)
    note(s, f"round {rnd}: posted {','.join(nums)} ({'plan' if dry else 'sent'}: {str(res)[:120]})")


def rounds_from_owner(s, commits, owner_hotkey_ss58):
    """Follow the owner's commitment too, so a validator that is not the owner knows the questions."""
    for c in commits:
        if c["hotkey"] == owner_hotkey_ss58 and c["text"]:
            parsed = P.parse_questions(c["text"])
            if parsed and str(parsed[0]) not in s["rounds"]:
                rnd, nums = parsed
                s["rounds"][str(rnd)] = dict(questions=nums, posted_block=c["block"], dry=False)
                for n in nums:
                    if n not in s["questions"]:
                        q = epo.question(n) or {}
                        s["questions"][n] = dict(round=rnd, priority=q.get("priority"), known=q.get("known", []),
                                                 divisional=bool(q.get("parents")), settled=None)


def watch_and_collect(s, commits):
    for c in commits:
        hk = c["hotkey"]
        if c["encrypted"]:
            recs = s["sealed"].setdefault(hk, [])
            if not recs or recs[-1]["commit_block"] != c["block"]:
                recs.append(dict(commit_block=c["block"], reveal_round=c["reveal_round"], uid=c["uid"], matched=False))
        for r in c["revealed"]:
            key = f"{hk}:{r['reveal_block']}"
            if key in s["seen_reveals"]:
                continue
            s["seen_reveals"].append(key)
            opened = P.open_payload(r["plaintext"])
            if not opened:
                note(s, f"uid {c['uid']}: unreadable reveal at {r['reveal_block']}")
                continue
            rnd, body = opened
            recs = [x for x in s["sealed"].get(hk, []) if not x["matched"] and x["commit_block"] < r["reveal_block"]]
            commit_block = recs[-1]["commit_block"] if recs else r["reveal_block"]
            if recs:
                recs[-1]["matched"] = True
            info = s["rounds"].get(str(rnd))
            if not info:
                note(s, f"uid {c['uid']}: answer for unknown round {rnd}")
                continue
            if commit_block > P.close_block(rnd) - P.CLOSE_MARGIN_BLOCKS:
                note(s, f"uid {c['uid']}: round {rnd} answer committed at {commit_block}, after the close")
                continue
            answers = {q: refs for q, refs in scoring.parse(body).items() if q in info["questions"]}
            s["answers"].append(dict(round=rnd, uid=c["uid"], hotkey=hk, commit_block=commit_block, answers=answers))
            note(s, f"uid {c['uid']}: round {rnd} answers to {len(answers)} questions, committed at {commit_block}")


def settle(s):
    for num, q in s["questions"].items():
        if q["settled"]:
            continue
        try:
            st = epo.settlement(num)
        except epo.EPOUnavailable as e:
            note(s, f"EPO unavailable, settlement deferred: {e}")
            return
        if not st:
            continue
        gold, known = set(st["gold"]), set(q["known"])
        rows = [scoring.Answer(a["uid"], a["commit_block"], [tuple(x) for x in a["answers"].get(num, [])])
                for a in s["answers"] if num in a["answers"]]
        s["scores"][num] = {str(u): v for u, v in scoring.score_question(rows, gold, known).items()}
        q["settled"] = dict(a3_date=st["a3_date"], gold=sorted(gold), payable=sorted(gold - known))
        note(s, f"{num}: settled ({st['a3_date']}), payable {len(gold - known)} of {len(gold)} X/Y, "
                f"scores {s['scores'][num]}")


def set_weights(s, sub, netuid, block, owner_uid, dry):
    if block - s["last_weights_block"] < WEIGHT_EVERY:
        return
    uids = [n["uid"] for n in chain.neurons(sub, netuid)]
    w = scoring.weights([{int(u): v for u, v in sc.items()} for sc in s["scores"].values()], uids)
    if not any(w.values()):
        w = {u: (1.0 if u == owner_uid else 0.0) for u in uids}
    res = chain.set_weights(sub, chain.wallet(OWNER_HOTKEY), netuid, w, dry=dry)
    s["last_weights_block"] = block
    note(s, f"weights at {block}: {({u: round(v, 3) for u, v in w.items() if v})} ({'plan' if dry else 'sent'}: {str(res)[:120]})")


def one_pass(args, s, sub):
    block = sub.block
    owner_ss58 = chain.wallet(OWNER_HOTKEY).hotkeypub.ss58_address
    if args.publish:
        publish(s, sub, args.netuid, block, args.dry)
    commits = chain.commitments(sub, args.netuid)
    rounds_from_owner(s, commits, owner_ss58)
    watch_and_collect(s, commits)
    settle(s)
    owner_uid = next((n["uid"] for n in chain.neurons(sub, args.netuid) if n["hotkey"] == owner_ss58), 0)
    set_weights(s, sub, args.netuid, block, owner_uid, args.dry)
    save(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry", action="store_true", help="plan every signed call instead of sending it")
    args = ap.parse_args()
    s = load()
    sub = chain.connect()
    while True:
        try:
            one_pass(args, s, sub)
        except Exception as e:  # noqa: BLE001  a pass that fails is logged and retried next poll
            note(s, f"pass failed: {type(e).__name__}: {e}")
            save(s)
            sub = chain.connect()
        if args.once:
            break
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
