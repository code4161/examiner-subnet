"""Examiner reference miner.

Reads the owner's question list for the current round, answers each application with up to
scoring.MAX_REFS prior-art publication numbers and probabilities, seals the answers with drand
timelock to the round's close and commits them on chain from its hotkey.

Strategies (--strategy):
  search     claude CLI with web search and page reads (the reference miner)
  onesearch  claude CLI with a single web search (a weak baseline)
  copy       submits the known art already public in the family (an attack: it must earn zero)

Usage: python -I miner.py --netuid N --hotkey miner1 --strategy search [--once] [--dry]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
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

MODEL = os.environ.get("EXAMINER_MINER_MODEL", "sonnet")
OWNER_SS58 = os.environ.get("EXAMINER_OWNER_SS58", "")
STATE = Path(os.environ.get("EXAMINER_MINER_STATE", Path(__file__).resolve().parent / ".state"))

PROMPT = {
    "search": ("Search the web for prior art against the patent claim below. Use several searches with different "
               "wordings and read pages as needed. Prefer documents that disclose every feature of the claim."),
    "onesearch": "Run exactly ONE web search for prior art against the patent claim below and answer from that results page.",
}
TAIL = ("\n\nReturn only documents published before {pri}. Do not cite {num} or any document of its own family. "
        "Answer with JSON only: {{\"refs\": [[\"publication number such as US20190182740A1\", probability 1-99 that a "
        "patent examiner cites it as X or Y], ...]}} with at most {k} entries, best first.\n\nClaim 1 of {num}:\n{claim}")


def search(strategy: str, q: dict) -> list[tuple[str, float]]:
    tools = "WebSearch" if strategy == "onesearch" else "WebSearch,WebFetch"
    prompt = PROMPT[strategy] + TAIL.format(pri=q["priority"], num=q["num"], claim=q["claim"][:3000], k=scoring.MAX_REFS)
    p = subprocess.run(["claude", "-p", prompt, "--model", MODEL, "--allowedTools", tools, "--strict-mcp-config",
                        "--mcp-config", '{"mcpServers":{}}', "--output-format", "json"],
                       capture_output=True, text=True, timeout=1200)
    try:
        result = json.loads(p.stdout).get("result", "")
    except ValueError:
        return []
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
    return search(strategy, q)


def current_questions(sub, netuid: int) -> tuple[int, list[str]] | None:
    for c in chain.commitments(sub, netuid):
        if c["hotkey"] == OWNER_SS58 and c["text"]:
            return P.parse_questions(c["text"])
    return None


def one_pass(args, sub, done: dict) -> None:
    block = sub.block
    got = current_questions(sub, args.netuid)
    if not got:
        print("no question list from the owner yet", flush=True)
        return
    rnd, nums = got
    if rnd != P.round_of(block) or str(rnd) in done:
        return
    if P.close_block(rnd) - block <= P.CLOSE_MARGIN_BLOCKS + 10:
        print(f"round {rnd}: too close to the close to answer", flush=True)
        return
    answers = {n: answer(args.strategy, n) for n in nums}
    payload = P.seal_payload(rnd, scoring.encode(answers))
    when = P.close_time(rnd, sub.block)
    reveal = timelock.round_at(when)
    res, actual = chain.post_sealed(sub, chain.wallet(args.hotkey), args.netuid, payload, reveal, dry=args.dry)
    done[str(rnd)] = dict(block=sub.block, reveal_round=actual, refs={n: len(r) for n, r in answers.items()})
    print(f"round {rnd}: sealed {sum(len(r) for r in answers.values())} references to reveal at drand {actual} "
          f"({when:%Y-%m-%d %H:%M}Z), {'plan' if args.dry else 'sent'}: {str(res)[:120]}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--hotkey", required=True)
    ap.add_argument("--strategy", choices=["search", "onesearch", "copy"], default="search")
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
