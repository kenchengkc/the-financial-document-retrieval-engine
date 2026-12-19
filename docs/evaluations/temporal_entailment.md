# What can a filing establish about a deal?

[Try the lab](https://thefdre.com/lab) · [Inspect the trial results](../../apps/web/app/lab/report.json)

Microsoft closed its acquisition of Activision Blizzard on October 13, 2023. Its
[July 10-K](https://www.sec.gov/Archives/edgar/data/789019/000095017023035122/msft-20230630.htm)
describes the agreement. The SEC accepted the
[quarterly report](https://www.sec.gov/Archives/edgar/data/789019/000095017023054855/msft-20230930.htm)
that confirms the closing on October 24 at 20:07:40 UTC.

| Had the deal closed by… | One second before the quarterly filing | At filing |
| --- | --- | --- |
| October 12 | Insufficient evidence | No |
| October 13 | Insufficient evidence | Yes |

The lab limits each answer to the selected excerpts. Microsoft also reported the closing in
[an October 13 8-K](https://www.sec.gov/Archives/edgar/data/789019/000119312523255762/d537928d8k.htm).
That filing falls outside this experiment. The cutoff tells us when the reader could use
a particular passage. It cannot tell us when the public first learned the news.

## What we tested

**Temporal entailment** asks whether the evidence supports or contradicts a claim about
a particular time. The [verifier](../../src/fdre/research/temporal_entailment.py) takes the
target, the day in the question, an evidence cutoff and excerpts from one buyer. It drops
later filings before reading any text. It looks for a single written date tied to language
such as “acquired” or “completed the acquisition of” and the target name.

A closing date on or before the selected day gives **yes**. A later closing gives **no**.
Missing evidence, a plan alone, conflicting dates or wording the rule cannot parse give
**insufficient evidence**. The comparison rule uses the same cutoff, date and target checks
but treats a date as a closing date regardless of what happened that day.

**Counterfactual grounding** tests whether changing the evidence changes the answer for
the right reason. For each deal, the evaluator asks about the day before closing and the
day of closing. It asks both questions one second before the filing and at acceptance.
At acceptance it also runs four edits per question, keeping any earlier excerpt in place.
That makes 12 trials per deal. The verifier never sees the edit type or answer key.

| Evidence edit | Expected behavior | Text rule correct | Date only correct |
| --- | --- | ---: | ---: |
| Remove the closing passage | Withhold both answers | 32/32 | 30/32 |
| Replace the closing with an expectation for the same date | Withhold both answers | 32/32 | 2/32 |
| Reword the closing without changing the date | Keep both answers | 32/32 | 30/32 |
| Move the closing date back one day in the original text | Change the earlier answer to yes and keep the later yes | 22/32 | 30/32 |

The lab labels the changes as simulations. Only original passages carry SEC citations.
The planned and reworded cases use one sentence template each, so high scores on those
rows tell us little about unfamiliar phrasing.

## Results from 16 evaluation companies

| Measure | Text rule | Date only |
| --- | ---: | ---: |
| Original evidence, just before acceptance | 32/32 | 30/32 |
| Original evidence, at acceptance | 22/32 | 30/32 |
| All trials including edits | 172/192 (89.6%) | 152/192 (79.2%) |
| Both the original and its edited counterpart correct | 88/128 (68.8%) | 90/128 (70.3%) |

The text rule did better overall because it recognized plans. On unedited evidence,
date matching won. Five companies account for all 20 missed answers. For example, Ecolab
described buying a business and supplied the target's name in parentheses. The rule
missed that link. Choose **Ecolab / Ovivo Electronics**, then reword the passage to see
the difference. A correct paraphrase still fails the paired test if the original failed.

Each pair uses the same buyer, question day and acceptance time. Each original appears
in four pairs. The 192 trials come from just 16 deals and share wording. Treat this as a
public development experiment. It provides no blind estimate of performance on future
filings or on the research panel's Ask feature.

## How confidence works

**Uncertainty calibration** estimates how often a yes or no answer is right. We used a
separate group of 16 companies. For each kind of wording we averaged the correctness of
the definite answers for each company on unedited evidence. Each company gets one vote.
We added one correct and one incorrect vote to keep a small perfect sample below 100%.

| Wording | Companies that gave a usable vote | Estimated confidence | Correct evaluation answers including edits |
| --- | ---: | ---: | ---: |
| Acquired | 4 | 5/6 (83.3%) | 12/12 |
| Explicit closing or completion | 8 | 9/10 (90%) | 64/64 |

Four calibration companies produced no definite answers. A wording group without any
votes has no score and the lab withholds its answer. The slider keeps scores at or above
the chosen minimum. Coverage falls from 76 of 192 trials to 64 at 84%, then to zero
above 90%. Of the 96 answerable trials, 20 received no answer even at a zero minimum.

The Brier score averages the squared difference between estimated confidence and
correctness (1 or 0) on scored answers, before applying the slider. It was 0.0128.
All 76 scored answers were correct. This sample is too small to establish reliable
probabilities or show that a higher threshold reduces errors. When the rule gives no
answers the error rate is undefined.

## Reproduce the pilot

The [32 closing excerpts](../../data/evals/temporal_acquisitions.json) and
[eight earlier disclosures](../../data/evals/temporal_pending.json) include the SEC
accession, primary document URL, form and acceptance time with its Eastern time offset.
Each excerpt is a contiguous span after normalizing whitespace. Some reports describe a
deal years later. Targets include companies, brands and businesses.

Version 1 reserves Microsoft for the demo. Of the other 31 deals, the 15 with the
lowest SHA-256 hashes of their UTF-8 IDs join Microsoft in evaluation. The remaining
16 supply the confidence estimates. The files record the split explicitly. The
[evaluator](../../src/fdre/evals/temporal_entailment.py) rejects duplicate buyer names,
SEC company IDs and filing accessions. The report records a digest of both input files'
validated records.

With the [development environment](../../CONTRIBUTING.md#python-environment) installed,
run these commands from the repository root.

```sh
uv run python -m scripts.benchmarks.temporal_entailment
uv run python -m scripts.benchmarks.temporal_entailment --output apps/web/app/lab/report.json
uv run pytest -q tests/unit/fdre/test_temporal_entailment.py tests/unit/fdre/test_temporal_benchmark.py
```

The first command prints a summary. The second rebuilds the static report that ships
with the page. The tests compare a fresh run with that file. Replaying the experiment
needs no database, network access, model keys or scheduled job.
