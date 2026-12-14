"""Examiner subnet protocol: rounds, the owner's question list, sealed miner answers.

Round r covers blocks [r * ROUND_BLOCKS, (r + 1) * ROUND_BLOCKS). The owner hotkey posts the
round's questions as a plain commitment:  ex2|<round>|<live EP numbers>|<replay EP numbers>
(live questions are open applications; replay questions are settled ones used for demonstration).
A miner posts its answers to that round as a timelocked commitment that the chain reveals at the
drand round matching the round's close, so no miner can read another's answer before then. The
plaintext is zlib-compressed scoring.encode() output prefixed with the round number.
"""
from __future__ import annotations

import datetime as dt
import zlib

ROUND_BLOCKS = 7200          # one day at 12 s a block
QUESTIONS_PER_ROUND = 4      # direct filings are about 22 a week (sample of 80 A2s, 2026-12-11)
REPLAY_PER_ROUND = 4
BLOCK_SECONDS = 12
CLOSE_MARGIN_BLOCKS = 25     # answers must land this many blocks before the close
# The chain reveals a sealed answer when its drand round arrives, a few blocks after the close
# (round 1201: close 8,654,400, reveals at 8,654,408). Nothing about round r is final until this
# many blocks after its close: the validator settles only after it, and a miner seals round r+1
# only after it, because a new commitment replaces a miner's pending one before it is revealed
# (miner3 lost its round 1201 answer that way, 2026-12-13).
REVEAL_GRACE_BLOCKS = 150    # 30 minutes
PREFIX = "ex2"


def round_of(block: int) -> int:
    return block // ROUND_BLOCKS


def close_block(rnd: int) -> int:
    return (rnd + 1) * ROUND_BLOCKS


def close_time(rnd: int, now_block: int, now: dt.datetime | None = None) -> dt.datetime:
    now = now or dt.datetime.now(dt.timezone.utc)
    return now + dt.timedelta(seconds=(close_block(rnd) - now_block) * BLOCK_SECONDS)


def questions_text(rnd: int, live: list[str], replay: list[str] | None = None) -> str:
    text = f"{PREFIX}|{rnd}|{','.join(live)}|{','.join(replay or [])}"
    if len(text.encode()) > 128:
        raise ValueError("question list exceeds a 128-byte raw commitment")
    return text


def parse_questions(text: str) -> tuple[int, list[str], list[str]] | None:
    parts = (text or "").strip().split("|")
    if len(parts) != 4 or parts[0] != PREFIX or not parts[1].isdigit():
        return None
    ok = lambda csv: [n for n in csv.split(",") if n.startswith("EP") and n[2:].isdigit()]
    return int(parts[1]), ok(parts[2]), ok(parts[3])


def seal_payload(rnd: int, encoded_answers: str) -> str:
    """Hex of the zlib-compressed '<round>#<answers>' plaintext, for commitment_info(encoding='hex')."""
    return zlib.compress(f"{rnd}#{encoded_answers}".encode(), 9).hex()


def open_payload(data: bytes | str) -> tuple[int, str] | None:
    if isinstance(data, str):
        data = data[2:] if data.startswith("0x") else data
        try:
            raw = bytes.fromhex(data)
        except ValueError:
            return None
    else:
        raw = bytes(data)
    try:
        text = zlib.decompress(raw).decode()
    except (zlib.error, UnicodeDecodeError):
        return None
    rnd, _, body = text.partition("#")
    return (int(rnd), body) if rnd.isdigit() else None
