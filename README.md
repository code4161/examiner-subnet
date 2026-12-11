# Examiner

A Bittensor subnet that pays miners for finding the prior art a patent examiner will cite, before the examiner publishes it.

## What it does

The European Patent Office publishes some applications before their search report is ready (kind A2). The search report follows as a separate publication (kind A3), a median **70 days** later, and it lists the documents the examiner found, each marked X or Y when it threatens the novelty or inventive step of a claim.

Each day the subnet owner posts **4** such applications as questions. Miners answer each with up to 10 publication numbers, sealed until the round closes. When the A3 appears, the examiner's X and Y citations settle the question. Nobody in the subnet holds the answer while the question is open, including the validator: the answer comes later, from an independent public source that no participant controls.

## Why it cannot be gamed

Sealed answers. A miner commits its answers as a drand timelocked commitment that the chain reveals at the round's close. No miner can read another's answer before the close, and an answer committed after the close (less a 25 block margin) is dropped.

Known art pays nothing. Any citation already public in the application's family when the question opened (a parent's search report, for a divisional application) is known art and scores zero. Copying the parent's report earns nothing; the reference miner with strategy copy exists to show that.

Finds, not guesses. Each examiner citation that was not known art pays 1, to the earliest sealed commitment that listed it. Miners whose commitments landed in the same block split it. A farm of UIDs sending the same answer shares one reward, however many UIDs it runs. The probabilities miners attach order the published output and are not paid, because a per-UID payment for calibration is what a farm multiplies.

Direct filings first. Euro-PCT entries are excluded, because their WO publication already carries an international search report. Divisional applications are used only when there are not enough direct filings, and their parent's citations count as known art.

## How a round runs

1. Round r covers blocks r x 7200 to (r + 1) x 7200, one day at 12 seconds a block.
2. The owner hotkey posts the round's questions as a plain commitment: ex1|round|EP4812345,EP4812346,...
3. Each miner commits its answers as a timelocked commitment whose reveal round matches the round's close. The plaintext is the round number and the answers, for example EP4799794=US20100140850:80,WO2015038714:40, compressed.
4. The validator records every sealed commitment with its block while it is still sealed, because once revealed the chain reports the reveal block instead.
5. When the EPO publishes the A3, the validator scores the question, adds the finds to each miner's total and sets weights. With no settled finds it gives all weight to the owner UID rather than paying for nothing.

## Measurements behind the design

From the EPO public publication server, read on 2026-12-11. Method and scripts are in MEASUREMENTS.md and measurements/.

| quantity | value |
|---|---|
| A2 publications | **410** a week in 2026 |
| A2 to A3 delay | median **70** days, 10th percentile 28, 90th percentile 119 |
| Divisional share of A2s | 57% (23 of 40) |
| Divisional citations already in the parent's report | **87%** (27 of 31) |
| Direct filings with at least one X or Y citation | **89%** (39 of 44) |
| Direct filings among A2s | 6% (5 of 80), about 22 a week |
| Open A2s expected to receive their A3 by 2027-01-09 | 821 of 4,730 |

## Running it

Python 3.11 or later and the Bittensor SDK:

    pip install -r requirements.txt

Tests, with no network and no chain:

    cd examiner
    python -I -m unittest discover -s . -p "test_*.py"

One-time setup, signed by the coldkey on an operator machine. The coldkey password arrives on stdin as JSON:

    echo '{"coldkey_password": "..."}' | python -I setup_chain.py status
    ... | python -I setup_chain.py subnet
    ... | python -I setup_chain.py register --netuid N

Validator and question publisher:

    python -I validator.py --netuid N --publish [--once] [--dry]

Reference miner:

    EXAMINER_OWNER_SS58=<owner hotkey address> python -I miner.py --netuid N --hotkey miner1 --strategy search

Strategies: search (the claude CLI with web search and page reads), onesearch (one web search, a weak baseline) and copy (submits the known art, and must earn zero). The --dry flag plans every signed call without sending it.

deploy/ holds the two systemd units used on the testnet host: one validator, and one miner instance per hotkey.

## Layout

| path | what |
|---|---|
| examiner/epo.py | EPO publication server client: questions, known art, settlement |
| examiner/scoring.py | the scoring rule and the wire format, pure functions |
| examiner/protocol.py | rounds, the question commitment, sealing |
| examiner/chain.py | every signed call, with a dry run on the same path |
| examiner/validator.py | publish, collect, settle, set weights |
| examiner/miner.py | reference miners |
| examiner/setup_chain.py | subnet creation and registration |
| examiner/test_*.py | planted attacks and the validator flow without a chain |
| measurements/ | the probes behind the table above |

## Licence

MIT.
