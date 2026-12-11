"""Scoring for the Examiner subnet. Pure functions: no network, no chain.

A miner's answer to one question is a list of up to 10 (publication number, probability that the
examiner cites it as X or Y). When the examiner's report appears:
  payable = examiner X/Y citations minus the known art recorded when the question opened
  each payable reference pays 1, to the earliest sealed commitment that listed it; miners whose
  commitments landed in the same block split it
Known art pays nothing, so copying the parent's report earns nothing. A farm of UIDs sending the
same answer shares one reward, however many UIDs it runs. The probabilities order the published
output; they are not paid, because a per-UID calibration payment is exactly what a farm multiplies.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MAX_REFS = 10


@dataclass
class Answer:
    uid: int
    block: int                                   # block of the sealed commitment that carried it
    refs: list[tuple[str, float]] = field(default_factory=list)


def parse(text: str) -> dict[str, list[tuple[str, float]]]:
    """Wire format: 'EP4799794=US20100140850:80,WO2015038714:40;EP4812345=...'.
    Probabilities are whole percent, 1 to 99. Bad entries are dropped, never guessed."""
    from epo import norm
    out: dict[str, list[tuple[str, float]]] = {}
    for part in text.strip().split(";"):
        if "=" not in part:
            continue
        q, body = part.split("=", 1)
        refs, seen = [], set()
        for item in body.split(","):
            if ":" not in item:
                continue
            num, pct = item.rsplit(":", 1)
            try:
                p = int(pct) / 100
            except ValueError:
                continue
            key = norm(num)
            if not key or key in seen or not 0.01 <= p <= 0.99:
                continue
            seen.add(key)
            refs.append((key, p))
            if len(refs) >= MAX_REFS:
                break
        out[q.strip().upper()] = refs
    return out


def encode(answers: dict[str, list[tuple[str, float]]]) -> str:
    return ";".join(q + "=" + ",".join(f"{n}:{max(1, min(99, round(p * 100)))}" for n, p in refs[:MAX_REFS])
                    for q, refs in answers.items())


def score_question(answers: list[Answer], gold: set[str], known: set[str]) -> dict[int, float]:
    """Score every miner on one settled question. Returns uid -> finds credited."""
    payable = gold - known
    scores = {a.uid: 0.0 for a in answers}
    for ref in payable:
        holders = [a for a in answers if any(n == ref for n, _ in a.refs)]
        if not holders:
            continue
        first = min(a.block for a in holders)
        winners = [a.uid for a in holders if a.block == first]
        for uid in winners:
            scores[uid] += 1 / len(winners)
    return scores


def weights(per_question: list[dict[int, float]], uids: list[int]) -> dict[int, float]:
    """Sum of settled question scores, normalised. All zero gives all zero: the validator then
    gives all weight to the owner UID rather than paying for nothing."""
    total = {u: 0.0 for u in uids}
    for s in per_question:
        for u, v in s.items():
            if u in total:
                total[u] += v
    z = sum(total.values())
    return {u: (v / z if z > 0 else 0.0) for u, v in total.items()}
