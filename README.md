# Examiner

A Bittensor subnet that ranks prior-art search against the one judge nobody in the subnet controls: the patent examiner. Testnet netuid **708**.

## What it does

The European Patent Office publishes some applications before their search report is ready (kind A2). The report follows as a separate publication (kind A3) and lists what the examiner found, each citation marked X or Y when it threatens a claim.

Each day the subnet owner posts **4** open applications as questions. Miners answer each with up to **25** publication numbers, each with the probability that the examiner will cite it as X or Y, sealed until the round closes. When the examiner's report appears, its X and Y citations settle the question.

The examiner works independently of the subnet and publishes on its own timetable, so the answer key is neither held by the validator nor written by a miner.

## Scoring

Every listed reference earns a log score against a base rate of **2%**:

| outcome | score |
|---|---|
| the examiner cites it as X or Y, and it was not known art | ln(p / 0.02) |
| anything else, including known art | ln((1 - p) / 0.98) |

When several hotkeys list the same reference on the same question, they share its score equally. Scores accumulate per hotkey and halve every **45 days**; weights are set from each hotkey's running total, floored at zero only as a total.

The 2% is measured: web-search miners listed 155 references on 10 settled questions and 3 were examiner X or Y citations (MEASUREMENTS.md).

## Attacks and what stops them

| attack | what happens |
|---|---|
| a farm of UIDs spraying different guesses | a guess at the base rate scores exactly 0 whatever the outcome, and a confident guess loses on average, so more UIDs add nothing |
| a farm copying one answer to many UIDs | the copies split one score |
| copying a parent application's search report | the parent's citations are known art and score as misses |
| sending extra answer sets with early reveals | only an answer committed before the close and still sealed at the close counts, one per hotkey per round |
| reading the answer before it is published | the examiner's report is mailed to the applicant a median **33 days** before the A3, and from then it is in the public file; a question counts only if its round closed before that mailing date, which the A3 itself records |
| backdating a commitment | the commit block is read from chain history at the block before the reveal, not from what a validator happened to observe |
| piling up losses and starting over | a hotkey in debt earns nothing until it has earned the debt back; a fresh hotkey costs a registration burn |

Questions are drawn with the round's first block hash as the seed, so nobody knows them before the round opens. Euro-PCT entries are excluded, because their WO publication already carries an international search report. Divisional applications fill in when direct filings run short, and their parent's citations count as known art.

## How a round runs

1. Round r covers blocks r x 7200 to (r + 1) x 7200, one day at 12 seconds a block.
2. The owner posts the questions as a plain commitment: ex2|round|live numbers|replay numbers.
3. Each miner commits its answers as a timelocked commitment that the chain reveals just after the close.
4. For each revealed answer, the validator reads the commit block from the chain's state one block before the reveal. Any validator, including one that starts later, rebuilds the same answers and scores from the chain and EPO's public documents.
5. When the A3 appears, the validator checks the mailing date, scores the question and sets weights.

## Timing

Live questions are applications **20 to 30 days** after publication. At 25 days, 80% of rounds close before the examiner's report is mailed, and 47% of all questions then settle within 60 days of the round. No clean question can settle in fewer than 19 days, because the A3 never followed its mailing faster than that in 305 settled cases. Netuid 708 sets immunity to **50,400 blocks** (7 days) so that a new miner has answers in flight before it can be pruned.

Replay rounds run beside the live ones on testnet. They pose applications whose report is already published, and they exercise the whole path on chain: sealing, reveal, commit-block lookup, scoring and weights. They measure the mechanism, not search skill, because the answer is public, and the validator labels every replay result. Testnet weights use replay scores only while no live question has settled.

## Who uses the output

A miner's settled record is a calibrated measure of how often its references turn out to be what an examiner cites, on fresh applications nobody had searched before. Paid prior-art work needs exactly that ranking of searchers: RWS AOP Connect pays **$2,500 to $7,000** per study (study listings, read 2026-12-02) and Unified Patents' PATROLL pays **$2,000** per contest (contest pages, read 2026-12-01), and both reward art beyond what an examiner already found. The subnet's record is how such work gets routed to the searchers who can find it.

## Measurements behind the design

From the EPO public publication server, read on 2026-12-11 and 2026-12-13. Method and scripts are in MEASUREMENTS.md and measurements/.

| quantity | value |
|---|---|
| A2 publications | **410** a week in 2026 |
| A2 to A3 delay | median **77** days in 305 settled cases |
| report mailed before the A3 | median **33** days, never fewer than 19 |
| divisional share of A2s | 57% (23 of 40) |
| divisional citations already in the parent's report | **87%** (27 of 31) |
| direct filings with at least one X or Y citation | **89%** (39 of 44) |
| direct filings among A2s | 6% (5 of 80), about 22 a week |
| examiner citations among web-search references | **2%** (3 of 155) |
| sealed payload, 4 questions of 25 references | 963 of the 1,024 bytes a timelocked commitment holds |

## Running it

Python 3.11 or later and the Bittensor SDK:

    pip install -r requirements.txt

Tests, with no network and no chain:

    cd examiner
    python -I -m unittest discover -s . -p "test_*.py"

One-time setup, signed by the coldkey on an operator machine. The coldkey password arrives on stdin as JSON:

    echo '{"coldkey_password": "..."}' | python -I setup_chain.py status
    ... | python -I setup_chain.py subnet
    ... | python -I setup_chain.py register --netuid N --max-burn 2

Validator and question publisher (EXAMINER_REPLAY=1 adds replay rounds):

    python -I validator.py --netuid N --publish [--once] [--dry]

Reference miner:

    EXAMINER_OWNER_SS58=<owner hotkey address> python -I miner.py --netuid N --hotkey miner1 --strategy search

Read-only view of a subnet from the chain, with no wallet: the round, the neurons, the owner's question list and each miner's sealed or revealed answers:

    python -I view.py --netuid 708 --owner <owner hotkey address>

Strategies: search (the claude CLI with web search and page reads), onesearch (one web search), copy (submits the known art) and spray (25 made-up numbers at 90%). The last two are attacks and must lose. The --dry flag plans every signed call without sending it.

deploy/ holds the systemd units used on the testnet host: one validator, and one miner instance per hotkey.

## Layout

| path | what |
|---|---|
| examiner/epo.py | EPO publication server client: questions, known art, settlement, mailing date |
| examiner/scoring.py | the scoring rule and the wire format, pure functions |
| examiner/protocol.py | rounds, the question commitment, sealing |
| examiner/chain.py | every signed call, with a dry run on the same path, and the chain-history reads |
| examiner/validator.py | publish, collect, settle, set weights |
| examiner/miner.py | reference miners and attacks |
| examiner/view.py | read-only view of a subnet from the chain |
| examiner/setup_chain.py | subnet creation and registration |
| examiner/test_*.py | the attacks above, each shown to lose, and the validator flow without a chain |
| measurements/ | the probes behind the table above |

## Licence

MIT.
