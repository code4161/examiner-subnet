"""Thin chain layer for the Examiner subnet on Bittensor SDK v11. Everything that signs goes
through here, so a dry run (plan) and the real call share one path."""
from __future__ import annotations

import os

import bittensor as bt
from bittensor.intents.commitments import commitment_info

NETWORK = os.environ.get("EXAMINER_NETWORK", "test")
WALLET = os.environ.get("EXAMINER_WALLET", "examiner")


def connect() -> "bt.Subtensor":
    return bt.Subtensor(NETWORK)


def wallet(hotkey: str) -> "bt.Wallet":
    return bt.Wallet(WALLET, hotkey)


def _text(data) -> str:
    """NeuronCommitment.data comes as 'raw:...', 'bigraw:...' or bytes; return the plaintext."""
    if isinstance(data, (bytes, bytearray)):
        return bytes(data).decode("utf-8", "replace")
    s = str(data or "")
    head, sep, rest = s.partition(":")
    return rest if sep and head.lower().startswith(("raw", "bigraw")) else s


def commitments(sub, netuid: int) -> list[dict]:
    """Every neuron's commitment. While sealed, block is the commit block; once the chain has
    revealed it, the SDK reports the reveal block there instead (the commit block is gone), so a
    validator must record the commit block while the payload is still sealed."""
    out = []
    for hotkey, c in sub.subnets.commitments(netuid).items():
        revealed = [dict(reveal_block=b, plaintext=p) for b, p in (c.revealed or [])]
        out.append(dict(hotkey=hotkey, uid=c.uid, block=c.block, text=_text(c.data),
                        encrypted=bool(c.encrypted), reveal_round=c.reveal_round, revealed=revealed))
    return out


def neurons(sub, netuid: int) -> list[dict]:
    mg = sub.subnets.metagraph(netuid)
    return [dict(uid=n.uid, hotkey=n.hotkey, coldkey=n.coldkey, permit=n.validator_permit,
                 incentive=n.incentive, emission=n.emission) for n in mg.neurons]


def post_plain(sub, w, netuid: int, text: str, dry: bool = False):
    info, _ = commitment_info(text)
    call = bt.calls.Commitments.set_commitment(netuid=netuid, info=info)
    return sub.plan(call, w) if dry else sub.submit_call(call, w, signer="hotkey")


def post_sealed(sub, w, netuid: int, hex_payload: str, reveal_round: int, dry: bool = False):
    info, actual = commitment_info(hex_payload, encoding="hex", reveal_round=reveal_round)
    call = bt.calls.Commitments.set_commitment(netuid=netuid, info=info)
    res = sub.plan(call, w) if dry else sub.submit_call(call, w, signer="hotkey")
    return res, actual


def set_weights(sub, w, netuid: int, weights: dict[int, float], dry: bool = False):
    uids = [u for u, v in weights.items() if v > 0]
    vals = [weights[u] for u in uids]
    intent = bt.SetWeights(netuid=netuid, uids=uids, weights=vals)
    return sub.plan(intent, w) if dry else sub.execute(intent, w)
