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
    """Every neuron's commitment. Revealed payloads come from RevealedCommitments read raw, in one
    map query: the SDK's NeuronCommitment.revealed drops the first payload byte (measured 2026-12-13,
    '0x78da33...' on chain came back '0xda33...'), which destroys a zlib header. Commit blocks of
    revealed answers come from chain history (sealed_at), not from here."""
    raw = {str(hk): list(v or []) for hk, v in sub.query_map(("Commitments", "RevealedCommitments"), [netuid])}
    out = []
    for hotkey, c in sub.subnets.commitments(netuid).items():
        revealed = [dict(reveal_block=int(b), plaintext=p) for p, b in raw.pop(hotkey, [])]
        out.append(dict(hotkey=hotkey, uid=c.uid, block=c.block, text=_text(c.data),
                        encrypted=bool(c.encrypted), reveal_round=c.reveal_round, revealed=revealed))
    for hotkey, v in raw.items():   # revealed, with no current commitment left
        out.append(dict(hotkey=hotkey, uid=None, block=None, text="", encrypted=False, reveal_round=None,
                        revealed=[dict(reveal_block=int(b), plaintext=p) for p, b in v]))
    return out


def sealed_at(sub, netuid: int, hotkey: str, reveal_block: int) -> dict | None:
    """The sealed commitment as the chain held it one block before its reveal: commit block and
    reveal round, read from historical state. Measured 2026-12-13 on testnet (netuid 708, miner3):
    CommitmentOf showed block 8,650,820 while sealed, was gone after the reveal at 8,650,837, and a
    read at block 8,650,836 still returned 8,650,820; test.finney serves state 650,000 blocks back.
    So any validator, including one that joins late or was down, rebuilds commit blocks from chain."""
    r = sub.query(("Commitments", "CommitmentOf"), [netuid, hotkey], block=reveal_block - 1)
    r = getattr(r, "value", r)
    if not r:
        return None
    fields = (r.get("info") or {}).get("fields") or []
    tle = next((f["TimelockEncrypted"] for f in fields if isinstance(f, dict) and "TimelockEncrypted" in f), None)
    return dict(commit_block=int(r["block"]), reveal_round=(tle or {}).get("reveal_round"), sealed=tle is not None)


def block_time(sub, block: int) -> int:
    """Unix seconds of a block, from the Timestamp pallet (ms on chain)."""
    v = sub.query(("Timestamp", "Now"), block=block)
    return int(getattr(v, "value", v)) // 1000


def block_hash(sub, block: int) -> str:
    return str(sub._call(sub._client._block_hash(block))) if hasattr(sub, "_client") else ""


def neurons(sub, netuid: int) -> list[dict]:
    mg = sub.subnets.metagraph(netuid)
    return [dict(uid=n.uid, hotkey=n.hotkey, coldkey=n.coldkey, permit=n.validator_permit,
                 incentive=n.incentive, emission=n.emission) for n in mg.neurons]


def _dry_call(sub, call, w):
    """plan() takes intents only; a raw call is dry-checked by encoding it for the signer, unsent."""
    x = sub.prepare_call(call, address=w.hotkeypub.ss58_address)
    return f"encoded {len(getattr(x, 'call_data', b''))} bytes for {w.hotkeypub.ss58_address[:8]}, not sent"


def post_plain(sub, w, netuid: int, text: str, dry: bool = False):
    info, _ = commitment_info(text)
    call = bt.calls.Commitments.set_commitment(netuid=netuid, info=info)
    return _dry_call(sub, call, w) if dry else sub.submit_call(call, w, signer="hotkey")


def post_sealed(sub, w, netuid: int, hex_payload: str, reveal_round: int, dry: bool = False):
    info, actual = commitment_info(hex_payload, encoding="hex", reveal_round=reveal_round)
    call = bt.calls.Commitments.set_commitment(netuid=netuid, info=info)
    res = _dry_call(sub, call, w) if dry else sub.submit_call(call, w, signer="hotkey")
    return res, actual


def set_weights(sub, w, netuid: int, weights: dict[int, float], dry: bool = False):
    uids = [u for u, v in weights.items() if v > 0]
    vals = [weights[u] for u in uids]
    intent = bt.SetWeights(netuid=netuid, uids=uids, weights=vals)
    return sub.plan(intent, w) if dry else sub.execute(intent, w)
