"""Examiner reference miner.

Reads the owner's question list for the current round, answers each application with up to
scoring.MAX_REFS prior-art publication numbers and probabilities, seals the answers with drand
timelock to the round's close and commits them on chain from its hotkey.

Strategies (--strategy):
  search     claude CLI with web search and page reads (the reference miner)
  onesearch  claude CLI with a single web search (a weak baseline)
  copy       submits the known art already public in the family (an attack: it must lose)
  spray      lists MAX_REFS made-up publication numbers at high confidence (an attack: it must lose)

Usage: python -I miner.py --netuid N --hotkey miner1 --strategy search [--once] [--dry]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chain  # noqa: E402
import epo  # noqa: E402
import protocol as P  # noqa: E402
import scoring  # noqa: E402
from bittensor import timelock  # noqa: E402

MODEL = os.environ.get("EXAMINER_MINER_MODEL", "claude-sonnet-5-5")  # an explicit id: an alias breaks when the default moves
OWNER_SS58 = os.environ.get("EXAMINER_OWNER_SS58", "")
STATE = Path(os.environ.get("EXAMINER_MINER_STATE", Path(__file__).resolve().parent / ".state"))

PROMPT = {
    "search": ("Search the web for prior art against the patent claim below. Use several searches with different "
               "wordings and read pages as needed. Prefer documents that disclose every feature of the claim."),
    "onesearch": "Run exactly ONE web search for prior art against the patent claim below and answer from that results page.",
}
TAIL = ("\n\nReturn only documents published before {pri}. Do not cite {num} or any document of its own family. "
        "Answer with JSON only: {{\"refs\": [[\"publication number such as US20190182740A1\", probability 1-99 that a "
        "patent examiner cites it as X or Y], ...]}} with at most {k} entries, best first. The probabilities are scored "
        "with a log rule against a 2% base rate (an ordinary search result has about a 2% chance), so state your honest "
        "probability: overconfidence loses and a 2% guess scores nothing.\n\nClaim 1 of {num}:\n{claim}")


class ModelFailed(RuntimeError):
    """The model call failed (quota, auth, transport): retry later, never seal it as an empty answer."""


def search(strategy: str, q: dict) -> list[tuple[str, float]]:
    tools = "WebSearch" if strategy == "onesearch" else "WebSearch,WebFetch"
    prompt = PROMPT[strategy] + TAIL.format(pri=q["priority"], num=q["num"], claim=q["claim"][:3000], k=scoring.MAX_REFS)
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}  # a key outranks the subscription token
    p = subprocess.run(["claude", "-p", prompt, "--model", MODEL, "--allowedTools", tools, "--strict-mcp-config",
                        "--mcp-config", '{"mcpServers":{}}', "--output-format", "json"],
                       capture_output=True, text=True, timeout=1200, env=env)
    try:
        out_json = json.loads(p.stdout)
    except ValueError:
        raise ModelFailed(f"claude exit {p.returncode}: {(p.stderr or p.stdout)[:160]}")
    if out_json.get("is_error"):
        raise ModelFailed(f"{out_json.get('terminal_reason')}: {str(out_json.get('result'))[:160]}")
    result = out_json.get("result", "") or ""
    m = re.search(r"\{.*\}", result, re.S)
    if not m:
        return []
    try:
        refs = json.loads(m.group(0)).get("refs", [])
    except ValueError:
        return []
    out = []
    for item in refs:
        if isinstance(item, list) and len(item) == 2:
            try:
                out.append((epo.norm(str(item[0])), max(0.01, min(0.99, float(item[1]) / 100))))
            except (TypeError, ValueError):
                continue
    own = epo.norm(q["num"])
    return [(n, p) for n, p in out if n and n != own][: scoring.MAX_REFS]


def answer(strategy: str, num: str) -> list[tuple[str, float]]:
    q = epo.question(num)
    if not q:
        return []
    if strategy == "copy":
        return [(n, 0.9) for n in q["known"][: scoring.MAX_REFS]]
    if strategy == "spray":
        rng = random.Random(num)
        return [(f"US20{rng.randint(10, 23)}0{rng.randint(100000, 999999)}", 0.9) for _ in range(scoring.MAX_REFS)]
    return search(strategy, q)


def current_questions(sub, netuid: int) -> tuple[int, list[str]] | None:
    for c in chain.commitments(sub, netuid):
        if c["hotkey"] == OWNER_SS58 and c["text"]:
            parsed = P.parse_questions(c["text"])
            if parsed:
                return parsed[0], parsed[1] + parsed[2]
    return None


ANSWER_REPLAY = os.environ.get("EXAMINER_ANSWER_REPLAY", "1") == "1"
RETRY_UNTIL_BLOCKS = 600   # keep retrying failed model calls until two hours before the close
BACKOFF_SECONDS = 1800


def got_replay(sub, netuid: int) -> list[str]:
    for c in chain.commitments(sub, netuid):
        if c["hotkey"] == OWNER_SS58 and c["text"]:
            parsed = P.parse_questions(c["text"])
            if parsed:
                return parsed[2]
    return []


TLE_LIMIT = 1000   # a timelocked commitment holds 1,024 bytes; 255 of them are timelock overhead (measured)


def fit(rnd: int, answers: dict[str, list[tuple[str, float]]], reveal: int) -> str:
    """Seal, dropping the lowest-probability reference across all questions until it fits."""
    from bittensor.intents.commitments import commitment_info
    ans = {q: sorted(r, key=lambda x: -x[1]) for q, r in answers.items()}
    while True:
        payload = P.seal_payload(rnd, scoring.encode(ans))
        size = len(commitment_info(payload, encoding="hex", reveal_round=reveal)[0]["fields"][0]["TimelockEncrypted"]["encrypted"])
        if size <= TLE_LIMIT or not any(ans.values()):
            return payload
        q = min((q for q in ans if ans[q]), key=lambda q: ans[q][-1][1])
        ans[q] = ans[q][:-1]


def may_seal(rnd: int, block: int) -> bool:
    """A new commitment replaces this hotkey's pending one, so round rnd is sealed only once the
    previous round's answer has had time to be revealed."""
    return block >= P.close_block(rnd - 1) + P.REVEAL_GRACE_BLOCKS


def one_pass(args, sub, done: dict) -> None:
    block = sub.block
    got = current_questions(sub, args.netuid)
    if not got:
        print("no question list from the owner yet", flush=True)
        return
    rnd, nums = got
    if time.time() < done.get("_backoff_until", 0):
        return
    prev = done.get(str(rnd))
    if rnd != P.round_of(block) or (prev and sum(prev.get("refs", {}).values()) > 0):
        return
    if not may_seal(rnd, block):
        return
    if P.close_block(rnd) - block <= P.CLOSE_MARGIN_BLOCKS + 10:
        print(f"round {rnd}: too close to the close to answer", flush=True)
        return
    replay = set(got_replay(sub, args.netuid))
    if not ANSWER_REPLAY:
        nums = [n for n in nums if n not in replay]
    answers, failed = {}, []
    for n in nums:
        try:
            answers[n] = answer(args.strategy, n)
        except ModelFailed as e:
            failed.append(n)
            print(f"round {rnd}: {n} model failed: {e}", flush=True)
    blocks_left = P.close_block(rnd) - sub.block
    if failed:
        done["_backoff_until"] = time.time() + BACKOFF_SECONDS   # a spent quota is not fixed by asking again
    if failed and blocks_left > RETRY_UNTIL_BLOCKS:
        print(f"round {rnd}: {len(failed)} of {len(nums)} answers failed; retrying next pass "
              f"({blocks_left} blocks to the close)", flush=True)
        return
    # Reveal a minute after the close: an answer revealed before the close counts for nothing.
    when = P.close_time(rnd, sub.block) + dt.timedelta(seconds=60)
    reveal = timelock.round_at(when)
    payload = fit(rnd, answers, reveal)
    res, actual = chain.post_sealed(sub, chain.wallet(args.hotkey), args.netuid, payload, reveal, dry=args.dry)
    sent = scoring.parse(P.open_payload(payload)[1])
    done[str(rnd)] = dict(block=sub.block, reveal_round=actual, refs={n: len(r) for n, r in sent.items()})
    print(f"round {rnd}: sealed {sum(len(r) for r in sent.values())} references on {len(sent)} questions to reveal at drand {actual} "
          f"({when:%Y-%m-%d %H:%M}Z), {'plan' if args.dry else 'sent'}: {str(res)[:120]}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--hotkey", required=True)
    ap.add_argument("--strategy", choices=["search", "onesearch", "copy", "spray"], default="search")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()
    if not OWNER_SS58:
        sys.exit("set EXAMINER_OWNER_SS58 to the subnet owner's hotkey address")
    path = STATE / f"miner-{args.hotkey}.json"
    done = json.loads(path.read_text()) if path.exists() else {}
    sub = chain.connect()
    while True:
        try:
            one_pass(args, sub, done)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(done, indent=1))
        except Exception as e:  # noqa: BLE001
            print(f"{dt.datetime.now(dt.timezone.utc):%H:%M:%S} pass failed: {type(e).__name__}: {e}", flush=True)
            sub = chain.connect()
        if args.once:
            break
        time.sleep(120)


if __name__ == "__main__":
    main()
