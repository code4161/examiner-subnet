"""Examiner validator and question publisher (the subnet owner runs both).

Each pass:
  1. publish  at a round's start, the owner hotkey posts the round's questions:
                live    open European applications (A2, no search report yet) aged LIVE_AGE days,
                        the age at which the examiner's report is least likely to be mailed yet
                replay  settled applications (A3 already out), only with EXAMINER_REPLAY=1: they run
                        the full chain path for a demonstration and measure no search skill
              drawn with the round's first block hash as the seed, so nobody knows them in advance
  2. collect  for every revealed answer, read the commit block from chain history (the block before
              the reveal), keep one answer per (hotkey, round): the last one sealed before the close
  3. settle   live: when the examiner's report (A3) appears, and only if the round closed BEFORE the
              report was mailed to the applicant (from then it is in the public file); replay: at once
  4. weights  decayed per-hotkey log scores (scoring.py); live scores first, replay scores only when
              EXAMINER_REPLAY_WEIGHTS=1 and no live question has settled; otherwise the owner uid

Everything a score depends on is on chain or in EPO's public documents, dated, so a second validator
that starts late rebuilds the same scores. State is one JSON file (a cache, not the record).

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
import traceback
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
# Measured 2026-12-13 on 305 settled cases: a one-day round opened on an A2 aged 25 days closes
# before the report is mailed 80% of the time, and 47% of those settle within 60 days; at 45-75
# days (the first design) most reports were already mailed, i.e. public.
LIVE_AGE = (int(os.environ.get("EXAMINER_LIVE_MIN_DAYS", "20")), int(os.environ.get("EXAMINER_LIVE_MAX_DAYS", "30")))
REPLAY = os.environ.get("EXAMINER_REPLAY", "0") == "1"
REPLAY_WEIGHTS = os.environ.get("EXAMINER_REPLAY_WEIGHTS", "0") == "1"
REPLAY_AGE = (120, 300)


def load() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"questions": {}, "rounds": {}, "answers": {}, "seen_reveals": [], "scores": {},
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


def _ymd(ts: int) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y%m%d")


def add_question(s: dict, num: str, rnd: int, kind: str, open_ymd: str) -> bool:
    q = epo.question(num, as_of=open_ymd)
    if not q or not q["priority"]:
        return False
    s["questions"][num] = dict(round=rnd, kind=kind, open=open_ymd, priority=q["priority"], known=q["known"],
                               divisional=bool(q["parents"]), family_checked=q["family_checked"], settled=None)
    return True


def pick(s: dict, rnd: int, seed: str, today: dt.date) -> tuple[list[str], list[str]]:
    rng = random.Random(seed)
    since, until = today - dt.timedelta(days=LIVE_AGE[1]), today - dt.timedelta(days=LIVE_AGE[0])
    pool = [n for n in epo.open_questions(since, until, limit=6 * P.QUESTIONS_PER_ROUND) if n not in s["questions"]]
    if len(pool) < P.QUESTIONS_PER_ROUND:  # direct filings run short: divisionals, their parent's art known
        pool += [n for n in epo.open_questions(since, until, limit=6 * P.QUESTIONS_PER_ROUND, direct_only=False)
                 if n not in s["questions"] and n not in pool]
    rng.shuffle(pool)
    live = []
    for n in pool:
        if len(live) >= P.QUESTIONS_PER_ROUND:
            break
        if add_question(s, n, rnd, "live", f"{today:%Y%m%d}"):
            live.append(n)
    replay = []
    if REPLAY:
        rs, ru = today - dt.timedelta(days=REPLAY_AGE[1]), today - dt.timedelta(days=REPLAY_AGE[0])
        rpool = [n for n in epo.replay_questions(rs, ru, limit=6 * P.REPLAY_PER_ROUND) if n not in s["questions"]]
        rng.shuffle(rpool)
        for n in rpool:
            if len(replay) >= P.REPLAY_PER_ROUND:
                break
            if add_question(s, n, rnd, "replay", f"{today:%Y%m%d}"):
                replay.append(n)
    return live, replay


def publish(s, sub, netuid, block, dry):
    rnd = P.round_of(block)
    if str(rnd) in s["rounds"]:
        return
    start = P.close_block(rnd - 1)
    seed = chain.block_hash(sub, start)
    today = dt.datetime.fromtimestamp(chain.block_time(sub, start), dt.timezone.utc).date()
    live, replay = pick(s, rnd, seed, today)
    if not live and not replay:
        note(s, f"round {rnd}: no question found to ask")
        return
    res = chain.post_plain(sub, chain.wallet(OWNER_HOTKEY), netuid, P.questions_text(rnd, live, replay), dry=dry)
    s["rounds"][str(rnd)] = dict(questions=live + replay, live=live, replay=replay, posted_block=block, seed=seed, dry=dry)
    note(s, f"round {rnd}: live {','.join(live) or '-'} replay {','.join(replay) or '-'} "
            f"({'plan' if dry else 'sent'}: {str(res)[:100]})")


def rounds_from_owner(s, sub, commits, owner_hotkey_ss58):
    """Follow the owner's question list, so a validator that is not the owner knows the questions."""
    for c in commits:
        if c["hotkey"] != owner_hotkey_ss58 or not c["text"]:
            continue
        parsed = P.parse_questions(c["text"])
        if not parsed or str(parsed[0]) in s["rounds"]:
            continue
        rnd, live, replay = parsed
        start = P.close_block(rnd - 1)
        open_ymd = _ymd(chain.block_time(sub, start)) if start > 0 else None
        s["rounds"][str(rnd)] = dict(questions=live + replay, live=live, replay=replay, posted_block=c["block"], dry=False)
        for n, kind in [(n, "live") for n in live] + [(n, "replay") for n in replay]:
            if n not in s["questions"]:
                add_question(s, n, rnd, kind, open_ymd)


def accept(rnd: int, commit_block: int, reveal_block: int) -> str | None:
    """None if the answer counts for round rnd, else the reason it does not. An answer counts only if
    it was committed before the close (minus a margin) and stayed sealed until then; a miner that sets
    an early reveal to send extra answer sets gets none of them counted."""
    close = P.close_block(rnd)
    if commit_block > close - P.CLOSE_MARGIN_BLOCKS:
        return f"committed at {commit_block}, after the close"
    if reveal_block < close - P.CLOSE_MARGIN_BLOCKS:
        return f"revealed at {reveal_block}, before the close"
    if commit_block < P.close_block(rnd - 1):
        return f"committed at {commit_block}, before the round opened"
    return None


def collect(s, sub, netuid, commits):
    seen = set(s["seen_reveals"])
    for c in commits:
        hk = c["hotkey"]
        for r in c["revealed"]:
            key = f"{hk}:{r['reveal_block']}"
            if key in seen:
                continue
            seen.add(key)
            s["seen_reveals"].append(key)
            opened = P.open_payload(r["plaintext"])
            if not opened:
                note(s, f"{hk[:8]}: unreadable reveal at {r['reveal_block']}")
                continue
            rnd, body = opened
            info = s["rounds"].get(str(rnd))
            if not info:
                note(s, f"{hk[:8]}: answer for unknown round {rnd}")
                continue
            sealed = chain.sealed_at(sub, netuid, hk, r["reveal_block"])
            if not sealed or not sealed["sealed"]:
                note(s, f"{hk[:8]}: round {rnd} reveal at {r['reveal_block']} has no sealed commitment before it")
                continue
            why = accept(rnd, sealed["commit_block"], r["reveal_block"])
            if why:
                note(s, f"{hk[:8]}: round {rnd} answer dropped: {why}")
                continue
            k = f"{hk}|{rnd}"
            old = s["answers"].get(k)
            if old and old["commit_block"] >= sealed["commit_block"]:
                continue
            answers = {q: refs for q, refs in scoring.parse(body).items() if q in info["questions"]}
            s["answers"][k] = dict(round=rnd, hotkey=hk, uid=c["uid"], commit_block=sealed["commit_block"],
                                   reveal_block=r["reveal_block"], answers=answers)
            note(s, f"{hk[:8]} (uid {c['uid']}): round {rnd} answers to {len(answers)} questions, "
                    f"committed at {sealed['commit_block']}")
    s["seen_reveals"] = s["seen_reveals"][-5000:]


def settle(s, sub, now_block):
    for num, q in s["questions"].items():
        if q["settled"]:
            continue
        close = P.close_block(q["round"])
        if now_block <= close + P.REVEAL_GRACE_BLOCKS:   # reveals land after the close; wait for them
            continue
        try:
            st = epo.settlement(num)
        except epo.EPOUnavailable as e:
            note(s, f"EPO unavailable, settlement deferred: {e}")
            return
        if not st:
            continue
        close_ymd = _ymd(chain.block_time(sub, close))
        gold, known = set(st["gold"]), set(q["known"])
        void = None
        if q["kind"] == "live" and (not st["mailed"] or st["mailed"] <= close_ymd):
            void = f"report mailed {st['mailed']}, round closed {close_ymd}: the answer was public"
        rows = [scoring.Answer(a["hotkey"], [tuple(x) for x in a["answers"].get(num, [])])
                for a in s["answers"].values() if a["round"] == q["round"] and num in a["answers"]]
        sc = {} if void else scoring.score_question(rows, gold, known)
        s["scores"][num] = sc
        q["settled"] = dict(a3_date=st["a3_date"], mailed=st["mailed"], close=close_ymd, gold=sorted(gold),
                            payable=sorted(gold - known), void=void)
        note(s, f"{num} ({q['kind']}): settled A3 {st['a3_date']}, "
                + (f"VOID: {void}" if void else f"payable {len(gold - known)} of {len(gold)} X/Y, "
                   f"scores {({k[:8]: round(v, 3) for k, v in sc.items()})}"))


def current_totals(s, kind: str, today: dt.date) -> dict[str, float]:
    rows = []
    for num, sc in s["scores"].items():
        q = s["questions"].get(num, {})
        if q.get("kind") != kind or not q.get("settled") or q["settled"].get("void"):
            continue
        a3 = q["settled"]["a3_date"]
        settled_on = max(dt.date(int(a3[:4]), int(a3[4:6]), int(a3[6:])),
                         dt.date(int(q["settled"]["close"][:4]), int(q["settled"]["close"][4:6]), int(q["settled"]["close"][6:])))
        rows.append(((today - settled_on).days, sc))
    return scoring.totals(rows)


def set_weights(s, sub, netuid, block, owner_uid, dry):
    if block - s["last_weights_block"] < WEIGHT_EVERY:
        return
    uid_of = {n["hotkey"]: n["uid"] for n in chain.neurons(sub, netuid)}
    today = dt.datetime.now(dt.timezone.utc).date()
    basis, total = "live", current_totals(s, "live", today)
    if not any(v > 0 for v in total.values()) and REPLAY_WEIGHTS:
        basis, total = "replay", current_totals(s, "replay", today)
    w = scoring.weights(total, uid_of)
    if not any(w.values()):
        basis, w = "owner (nothing settled yet)", {owner_uid: 1.0}
    res = chain.set_weights(sub, chain.wallet(OWNER_HOTKEY), netuid, w, dry=dry)
    s["last_weights_block"] = block
    note(s, f"weights at {block} on {basis}: {({u: round(v, 3) for u, v in w.items() if v})} "
            f"({'plan' if dry else 'sent'}: {str(res)[:100]})")


def one_pass(args, s, sub):
    block = sub.block
    owner_ss58 = chain.wallet(OWNER_HOTKEY).hotkeypub.ss58_address
    if args.publish:
        publish(s, sub, args.netuid, block, args.dry)
    commits = chain.commitments(sub, args.netuid)
    rounds_from_owner(s, sub, commits, owner_ss58)
    collect(s, sub, args.netuid, commits)
    settle(s, sub, block)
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
            tb = traceback.extract_tb(e.__traceback__)
            where = " < ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(tb[-4:]))
            note(s, f"pass failed: {type(e).__name__}: {e} at {where}")
            save(s)
            sub = chain.connect()
        if args.once:
            break
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
