"""One-time testnet setup for the Examiner subnet, signed by the coldkey on an operator machine
(the coldkey never goes to the validator or miner host). The coldkey password comes on stdin as
JSON, {"coldkey_password": "..."}, from whatever secret store holds it:

  <secret store read> | python -I setup_chain.py status|subnet|register [--netuid N] [--dry]

  status    coldkey balance, subnet registration cost, network rate limit, our subnets
  subnet    RegisterSubnet then StartCall; prints the new netuid
  register  BurnedRegister owner, miner1, miner2, miner3 on --netuid
"""
from __future__ import annotations

import argparse
import json
import sys

import bittensor as bt

WALLET = "examiner"
HOTKEYS = ["owner", "miner1", "miner2", "miner3"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["status", "subnet", "register"])
    ap.add_argument("--netuid", type=int)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--max-burn", type=float, default=0.01,
                    help="refuse a registration whose burn is above this many TAO (new testnet subnets start near 1)")
    args = ap.parse_args()
    raw = "" if sys.stdin.isatty() else sys.stdin.read().strip()
    secret = json.loads(raw) if raw else {}
    pw = secret.get("coldkey_password")
    sub = bt.Subtensor("test")
    cold = bt.Wallet(WALLET, "owner")
    addr = cold.coldkeypub.ss58_address
    if args.action == "status":
        print("coldkey", addr)
        print("balance", sub.balances.balance(addr))
        print("subnet registration cost", sub.subnets.subnet_registration_cost())
        return
    if not pw:
        sys.exit("pipe {\"coldkey_password\": ...} on stdin: the coldkey password is needed to sign")
    import os
    os.environ["BT_WALLET_PASSWORD"] = pw
    run = (lambda intent, w: sub.plan(intent, w)) if args.dry else (lambda intent, w: sub.execute(intent, w))
    if args.action == "subnet":
        r = run(bt.RegisterSubnet(), cold)
        print("RegisterSubnet", r)
        if args.dry:
            return
        netuid = None
        data = getattr(r, "data", None) or {}
        netuid = data.get("netuid") if isinstance(data, dict) else None
        for ev in getattr(r, "events", []) or []:
            if "NetworkAdded" in str(ev):
                print("event", ev)
        print("netuid", netuid, "(if None, read it from the NetworkAdded event above)")
        if netuid is not None:
            print("StartCall", sub.execute(bt.StartCall(netuid=netuid), cold))
        return
    if args.action == "register":
        if args.netuid is None:
            sys.exit("--netuid is required")
        # RegisterSubnet already puts the owner hotkey at uid 0; registering it again burns for nothing.
        n = sub.query(("SubtensorModule", "SubnetworkN"), [args.netuid])
        n = int(getattr(n, "value", n) or 0)
        have = set()
        for uid in range(n):
            k = sub.query(("SubtensorModule", "Keys"), [args.netuid, uid])
            have.add(str(getattr(k, "value", k)))
        print("burn now", sub.query(("SubtensorModule", "Burn"), [args.netuid]), "rao; cap", args.max_burn, "TAO")
        for hk in HOTKEYS:
            w = bt.Wallet(WALLET, hk)
            if w.hotkey.ss58_address in have:
                print(hk, "already registered, skipped")
                continue
            print(hk, run(bt.BurnedRegister(netuid=args.netuid, max_burn_tao=args.max_burn), w))


if __name__ == "__main__":
    main()
