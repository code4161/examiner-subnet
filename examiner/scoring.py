"""Scoring for the Examiner subnet. Pure functions: no network, no chain.

A miner's answer to one question is a list of up to MAX_REFS (publication number, p), where p is
the miner's probability that the examiner cites that publication as X or Y. When the examiner's
report settles the question:

  payable = examiner X/Y citations minus the known art recorded when the question opened
  each listed reference scores a log score against the base rate B:
      ln(p / B)              if it is payable
      ln((1 - p) / (1 - B))  if it is not (a miss, or known art)
  k hotkeys that listed the same reference on the same question share its score, 1/k each

Why this shape (design review 2026-12-13):
  * A guess stated at the base rate scores exactly 0 whatever happens, so guesses spread across
    many UIDs earn nothing; overconfident guesses lose. The only way to score is to beat an
    ordinary search, which hits about B of what it lists.
  * The rule is proper: a miner maximises its expected score by stating its true probability, so
    the published ranking is honest.
  * Sharing a duplicated reference means a farm that copies one answer to many UIDs splits one
    score instead of multiplying it.
  * Known art scores as a miss, so copying what the family already cites loses.
  * Totals are kept per hotkey with decay and only the TOTAL is floored at zero when weights are
    set, so a loss is a debt the hotkey must earn back; clearing it means a new registration,
    which costs the burn.

B = 0.02 is measured: claude CLI web-search miners listed 155 references on 10 settled questions
and 3 were examiner X/Y citations (1.5% one search, 2.2% several; research R4, 2026-12-11).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

MAX_REFS = 25          # 4 questions x 25 references seal to 963 of the 1,024 bytes a timelocked commitment holds
BASE_RATE = 0.02
P_MIN, P_MAX = 0.01, 0.99
HALF_LIFE_DAYS = 45.0  # a settled question's weight halves every 45 days after it settles


@dataclass
class Answer:
    hotkey: str
    refs: list[tuple[str, float]] = field(default_factory=list)


def parse(text: str) -> dict[str, list[tuple[str, float]]]:
    """Wire format: 'EP4799794=US20100140850:80,WO2015038714:40;EP4812345=...'.
    Probabilities are whole percent, 1 to 99. Bad or duplicate entries are dropped, never guessed."""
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
            if not key or key in seen or not P_MIN <= p <= P_MAX:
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


def ref_score(p: float, hit: bool, base: float = BASE_RATE) -> float:
    p = min(P_MAX, max(P_MIN, p))
    return math.log(p / base) if hit else math.log((1 - p) / (1 - base))


def score_question(answers: list[Answer], gold: set[str], known: set[str]) -> dict[str, float]:
    """Score every hotkey on one settled question. Returns hotkey -> score (may be negative)."""
    payable = gold - known
    listers: dict[str, list[tuple[str, float]]] = {}
    for a in answers:
        for n, p in a.refs:
            listers.setdefault(n, []).append((a.hotkey, p))
    scores = {a.hotkey: 0.0 for a in answers}
    for n, holders in listers.items():
        hit = n in payable
        k = len(holders)
        for hk, p in holders:
            scores[hk] += ref_score(p, hit) / k
    return scores


def decay(age_days: float) -> float:
    return 0.5 ** (max(0.0, age_days) / HALF_LIFE_DAYS)


def totals(settled: list[tuple[float, dict[str, float]]]) -> dict[str, float]:
    """settled: (age in days since the question settled, hotkey -> score). Decayed sum per hotkey."""
    out: dict[str, float] = {}
    for age, sc in settled:
        w = decay(age)
        for hk, v in sc.items():
            out[hk] = out.get(hk, 0.0) + w * v
    return out


def weights(total: dict[str, float], uid_of: dict[str, int]) -> dict[int, float]:
    """Normalised weights over the hotkeys currently registered. Only the decayed TOTAL is floored
    at zero, so a hotkey in debt gets nothing until it earns the debt back. All zero gives all zero:
    the validator then gives all weight to the owner UID rather than paying for nothing."""
    pos = {uid_of[hk]: max(0.0, v) for hk, v in total.items() if hk in uid_of}
    z = sum(pos.values())
    return {u: (v / z if z > 0 else 0.0) for u, v in pos.items()}
