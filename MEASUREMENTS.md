# Measurements

All figures were read on 2026-12-11 from the EPO public publication server, data.epo.org/publication-server/rest/v1.2, with no login and 3 seconds between requests. The scripts are in measurements/; run them from that folder, where they keep downloaded pages under raw/.

## The oracle

EPO kind codes: "A2: European patent application published without European search report (search report not available at the publication date)" and "A3: Separate publication of the European search report" (epo.org, read 2026-12-11). In the A3 XML each citation carries a patent number or a non-patent reference, a category (X, Y or A), the claims it bears on and the passage. The dates used are B430 (A2 publication), B405 (A3 publication) and B320 (priority); B620 names a divisional's parent and B870 marks a Euro-PCT entry.

## Supply and delay (weeks.sh, supply.py)

| quantity | value |
|---|---|
| A2 publications | 21,541 in 2025 (406 a week); 20,080 in 2026 to 12-09 (410 a week) |
| A2 share of A1 plus A2 | 11.3% in 2025, 11.2% in 2026 |
| A2 to A3 delay, 2025 A2s | median 70 days, 10th percentile 28, 90th percentile 119 |
| A2s with no A3 by 2026-12-09 | 26 to 28% |

## What the examiner cites (sample.py)

A sample of 24 A3s from 4 weeks: claim 1 was present in all 24 A2s, 94 citations (3.9 a case), X 34, Y 13, A only 45, 85 patent and 9 non-patent citations, and 16 of 24 cases had at least one X or Y.

## Divisionals repeat their parent (parents.py, ext.py)

23 of 40 A2s were divisional applications (57%); 0 of 20 A1s were. For 7 divisionals whose parent's report is on the server, 27 of their 31 patent citations (87%) were already in that report. This is why citations public in the family when a question opens are known art and pay nothing.

## Direct filings (nondiv.py)

Walking 2026 A3 publications at even steps: 293 read, 249 divisionals, 44 non-divisional. Of the 44, 39 had an X or Y citation (89%) and 36 an X (82%), with 183 citations in total.

## Euro-PCT entries

Euro-PCT entries (B860 and B870) are published as bibliography only, with no claims, and point to a WO publication that already carries an international search report. They are excluded from the question pool.

## Questions available (examiner/supply_direct.out)

One weekly list from 63 days earlier had 356 A2s. A sample of 80 read 63 divisionals, 12 Euro-PCT entries and 5 direct filings (6%), which is about 22 direct questions a week. Rounds are therefore one a day with 4 questions, direct filings first and divisionals as the fallback.

## Settlement before the hackathon deadline (settle.py)

4,730 A2s published since 2026-06-01 had no A3 in the 2026-12-09 list. Weighting each by the 2025 cohort's delay distribution, conditioned on its current age, gives 821 expected to receive their A3 by 2027-01-09. The October 2026 cohort is the largest source: 1,066 open, 372 expected (35%).

## Weak against strong search (spread.py)

Ten settled direct cases with 20 examiner X or Y numbers. Both arms ran the claude CLI (model sonnet) with web search on claim 1 and the priority date; a hit is an exact publication number match without the kind code.

| arm | searches per case | X or Y numbers hit | cases with a hit |
|---|---|---|---|
| weak | 1 | 1 of 20 | 1 of 10 |
| strong | 2 to 5 | 2 of 20 | 2 of 10 |

Three weak runs put the target's own number into a search query; without them 7 cases remain, with 1 hit in each arm. Ten cases cannot separate the arms. They show that generic web search reaches one examiner citation in ten, so a miner with structured patent search (classification, full text, family lookup) has wide room above the reference miner.
