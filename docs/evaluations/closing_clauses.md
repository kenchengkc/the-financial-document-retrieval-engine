# Which transaction does the date describe?

[View the lab](https://thefdre.com/lab#closing-clauses) ·
[Inspect the predictions](../../data/evals/results/temporal-hybrid-v3/first_run.jsonl) ·
[Reproduce the run](#reproduce-the-run)

**The new checks recovered the four known misses. They made no difference
on the 32 new buyers.** Both versions passed the same 59 distinct inputs
to the model and made identical decisions on all 448 trials. Each got both
dates right for 27 buyers and withheld answers for five. With zero wins and
zero losses, the paired test gives p = 1. This sample gives us no basis for
claiming an improvement or switching the live research panel to the new reader.

The changes took recognition from 123 to 127 of 128 buyers in development.
Those filings helped shape the rules. The results below come from separate
buyers and independently written fictional examples.

## Results on new filings

| Measure | Model alone | Previous hybrid | New hybrid |
| --- | ---: | ---: | ---: |
| Buyers with both dates correct | 22/32 | 27/32 | 27/32 |
| Individual dates correct at filing | 54/64 | 54/64 | 54/64 |
| Answers given before disclosure | 26/64 | 0/64 | 0/64 |
| Yes changed to no after an earlier close | 25/31 | 0/27 | 0/27 |
| Correct yes after an earlier close | 5/32 | 27/32 | 27/32 |
| Correct across all trials | 239/448 | 426/448 | 426/448 |
| Both original and edit correct | 121/320 | 268/320 | 268/320 |
| Wrong answers among yes or no responses | 208/349 | 0/170 | 0/170 |

The reversal rate counts only original yes answers. Each hybrid answered
170 of 192 questions with sufficient evidence. Both withheld all 256 answers
where the evidence was insufficient, including all simulated partnerships.
The 22 unanswered questions with enough evidence came from five missed deals,
their earlier-date edits and one paraphrased deal.

### Where the filters stopped

All five real misses stopped before the model.

- [Kimco Realty](https://www.sec.gov/Archives/edgar/data/879101/000143774924014590/kim20240331_10q.htm)
  identified itself as “the Company” in the merger sentence. The new check
  requires the surviving buyer’s name.
- [L3Harris](https://www.sec.gov/Archives/edgar/data/202058/000020205823000057/hrs-20230929.htm)
  defined an acronym in a longer heading. The next sentence used that acronym.
  The new check recognizes a shortened name only when the opening words match.
- [ServiceNow](https://www.sec.gov/Archives/edgar/data/1373715/000137371526000007/now-20251231.htm)
  dated the acquisition inside a statement about issuing shares.
- [Uber](https://www.sec.gov/Archives/edgar/data/1543151/000154315121000014/uber-20201231.htm)
  gave the acquisition date while explaining when it began consolidating results.
- [Cencora](https://www.sec.gov/Archives/edgar/data/1140859/000114085923000084/abc-20230331.htm)
  placed the effective date between the target and the price.

The sample favors short, explicitly dated disclosures. It tests how well a
reader interprets a passage about a known buyer and target. It cannot tell us
how often retrieval finds the right passage or whether the model encountered a
company during training. These cases are now public regression examples.

## Did the checks transfer to different wording?

The [12 fictional pairs](../../data/evals/results/temporal-hybrid-v3/pairs.json)
test whether the reader recognizes a purchase while rejecting a similar
statement. For example, one company bought another. In the paired statement
it bought tooling from that company instead. The new reader distinguished
the two. The previous reader withheld both answers.

| Construction | Previous hybrid | New hybrid |
| --- | ---: | ---: |
| Closing inside a longer sentence | 1/3 | 3/3 |
| Full name in a heading | 0/3 | 0/3 |
| Purchase of remaining ownership | 0/3 | 0/3 |
| Merger | 1/3 | 1/3 |
| Total pairs passed | 2/12 | 4/12 |
| False confirmations | 0/12 | 0/12 |

Both gains came from relative clauses. The other three changes recovered
their original examples but showed no gain here. The [paired predictions](../../data/evals/results/temporal-hybrid-v3/pair_results.json)
remain separate from the SEC results.

## Protocol fixed before scoring

We used the [four previous misses](closing_recognition.md#which-deals-did-they-miss)
and all 128 published buyers for development. This study compares the previous
hybrid (v2) with a reader that checks the roles of words in a closing statement
(v3). Neither reader uses company-specific rules.

Both readers ask the same [local model](local_nli.md#reproduce-the-results)
whether the buyer completed the acquisition of the target. We use
`cross-encoder/nli-deberta-v3-small` at revision
`fa2804872c3b4bd748f38c0185cc85775361e735` on one CPU thread.
The model sees the unedited wording with the date replaced by “that date.”
It must score support above both contradiction and neutral. Code checks
filing availability, rejects conflicting dates and compares the closing day
with the deadline. Moving the deadline cannot change the model input.

The new reader also considers these constructions.

- A clause such as “Orbit, which we acquired on April 3, 2025, operates in Europe”
  dates the purchase even though the sentence continues.
- A transaction heading can supply the target’s full name when the next
  sentence repeats the transaction type and uses a shorter form of that name.
- In a purchase of all remaining shares, “did not already own” describes
  ownership before the deal. A denial of the purchase still blocks an answer.
- “Orbit merged into Summit” identifies the surviving company. The order of
  the names matters.

These checks determine which passages reach the model. They cannot establish
that an acquisition happened on their own.

### New evidence

Independent collectors checked 32 buyers against the four earlier cohorts
using names, aliases, issuer identifiers, deals and filing accessions. They
verified each excerpt, filing and acceptance time against SEC records. Each
closing passage has a named target and a single written date. For earlier
disclosures they checked up to three annual or quarterly filings in the
430 days before closing, favoring dated agreements. They found 20 matching
excerpts. All excerpts have at most 25 words.

A separate writer prepared 12 fictional pairs without reading the implementation.
Each pair describes a completed deal and a similar statement that does not
establish a closing. There are three pairs for each construction. No model
output informed selection. All three files stayed private under the
[holdout policy](holdout_policy.md) until the scoring code and these hashes
were committed.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `95ec6bd3dfbfe6478effdfed62a34c8654f1bc5c824031419e6b65b19c56d407` |
| temporal_pending.json | `bb72dae2c8d99ec4328e72e1622a0c5f1c26ab60679046fb43ba981371f34f4b` |
| pairs.json | `66f72a0809326190bed4f7ee4d76a6b9c33a9fbae8e7a9128c4c998f395e77b7` |

### How to score the run

Repeat the [14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run).
Count a buyer once if the reader correctly answers both questions on actual
evidence at filing time. The answer is no for the day before closing and yes
for closing day. Compare v3 with v2 using a two-sided exact McNemar test.
Only buyers where the two methods differ contribute to this test. The
448 trials and 320 original/edit pairs are related observations.

Count an improvement on this sample only if v3 wins more buyers than it
loses, makes no more wrong yes or no calls overall, never answers before
disclosure, and never changes yes to no when the closing moves a day
earlier at a fixed deadline. Require p below 0.05 for a conclusive primary
result. Report how many questions each reader answers and any misses.

Score the fictional pairs separately at the October 13, 2023 deadline,
with both passages available individually on October 24. A pair passes only
if the reader says yes on the purchase and withholds on the other statement.
Report false confirmations separately. Any new false confirmation blocks
a recommendation to adopt v3. Publish the first run regardless of outcome.
The experiment does not change live research decisions.

## Reproduce the run

The [frozen revision](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/38983556a54a3ba0020638f787c90e05e0e88f0c)
records the scoring code and input hashes. The
[manifest](../../data/evals/results/temporal-hybrid-v3/manifest.json) records
the environment and file hashes. The development scores cover only the four
previous misses. The site reads [saved counts](../../apps/web/app/lab/scoped.json).

Run the regression tests to replay the saved scores and verify the hashes,
citations, dates and website counts. This needs no model packages.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_local_nli.py
```

For inference, follow the [one-time local setup](local_nli.md#reproduce-the-results)
and choose an unused output path.

```sh
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
sample=data/evals/results/temporal-hybrid-v3
uv run --no-sync --with torch==2.9.1 --with transformers==4.57.6 \
  python -m scripts.benchmarks.local_nli --scoped \
  --input "$sample" --output /tmp/fdre-clauses-rerun.jsonl
uv run --no-sync --with torch==2.9.1 --with transformers==4.57.6 \
  python - "$sample/pairs.json" <<'PY'
import json
import sys
from pathlib import Path
from fdre.evals.local_nli import contrast_predictions, local_predictor

print(json.dumps(contrast_predictions(Path(sys.argv[1]), local_predictor()), indent=2))
PY
```

The SEC comparison took 23 seconds on an Apple silicon Mac using cached
weights. The direct model ran 400 times. The hybrids reused scores for
identical masked passages and claims. On the same machine the rerun
reproduced the predictions, summary and fictional results byte for byte.
