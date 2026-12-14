"""Read-only view of an Examiner subnet from the chain: the round, the neurons, the owner's question
list, and each miner's sealed or revealed answers. No wallet, nothing signed.
  python -I view.py --netuid 708 [--owner <owner hotkey ss58>]"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chain  # noqa: E402
import protocol as P  # noqa: E402
import scoring  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--owner", default=os.environ.get("EXAMINER_OWNER_SS58", ""))
    args = ap.parse_args()
    sub = chain.connect()
    block = sub.block
    rnd = P.round_of(block)
    left = P.close_block(rnd) - block
    print(f"netuid {args.netuid} on {chain.NETWORK}net, block {block:,}")
    print(f"round {rnd}: closes at block {P.close_block(rnd):,} ({left:,} blocks, ~{left * P.BLOCK_SECONDS / 3600:.1f} h)\n")

    print("uid  hotkey    validator  incentive")
    for n in sorted(chain.neurons(sub, args.netuid), key=lambda n: n["uid"]):
        role = "owner" if n["hotkey"] == args.owner else "miner"
        print(f"{n['uid']:>3}  {n['hotkey'][:8]}  {'yes' if n['permit'] else 'no':<9}  {float(n['incentive']):.3f}  {role}")

    commits = chain.commitments(sub, args.netuid)
    for c in commits:
        if c["hotkey"] == args.owner and (q := P.parse_questions(c["text"])):
            print(f"\nquestions posted by the owner for round {q[0]} (block {c['block']:,}):")
            print("  live   ", " ".join(q[1]))
            print("  replay ", " ".join(q[2]))

    print("\nminer answers")
    for c in sorted(commits, key=lambda c: (c["uid"] is None, c["uid"] or 0)):
        if c["hotkey"] == args.owner:
            continue
        who = f"uid {c['uid']}" if c["uid"] is not None else "gone"
        state = (f"sealed at block {c['block']:,}, reveals at drand round {c['reveal_round']}"
                 if c["encrypted"] else "nothing sealed now")
        print(f"  {who} {c['hotkey'][:8]}: {state}")
        for r in c["revealed"][-2:]:
            opened = P.open_payload(r["plaintext"])
            if opened and opened[0] > 0:   # round 0 is a pre-launch test reveal
                ans = scoring.parse(opened[1])
                refs = sum(len(v) for v in ans.values())
                print(f"      revealed at block {r['reveal_block']:,}: round {opened[0]}, "
                      f"{refs} references on {len(ans)} questions")


if __name__ == "__main__":
    main()
