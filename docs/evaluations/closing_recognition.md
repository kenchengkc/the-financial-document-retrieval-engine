# Recognizing more acquisitions without changing date comparisons

[View the comparison](https://thefdre.com/lab#closing-recognition) ·
[Inspect the predictions](../../data/evals/results/temporal-hybrid-v2/first_run.jsonl) ·
[Reproduce the run](#reproduce-the-run)

**The two hybrids tied.** They answered both date questions correctly for the
same 28 of 32 new buyers and withheld answers for the other four. Neither
version won a buyer the other missed (paired p = 1). With no differences
between them, this test gives us no reason to switch the live research panel
to the revised reader. It also cannot establish that the two methods work
equally well on other filings.

The result looked different during development. On the 96 buyers we used to
choose the changes, the original hybrid recognized 83 closings, the revised
filters with the old question recognized 90 and the new wording brought that
to 95. On the new buyers all three made identical decisions.

| Measure | Text rule | Date only | Direct DeBERTa | Original hybrid | Revised hybrid |
| --- | ---: | ---: | ---: | ---: | ---: |
| Buyers with both dates correct | 14/32 | 17/32 | 26/32 | 28/32 | 28/32 |
| Individual dates correct at filing | 28/64 | 34/64 | 58/64 | 56/64 | 56/64 |
| Correct yes after moving the close earlier | 14/32 | 17/32 | 3/32 | 28/32 | 28/32 |
| Yes changed to no after an earlier close | 0 | 0 | 29 | 0 | 0 |
| Correctly withheld on partnerships | 64/64 | 30/64 | 21/64 | 64/64 | 64/64 |
| Correct across all trials | 376/448 | 230/448 | 236/448 | 432/448 | 432/448 |
| Both original and edit correct | 140/320 | 102/320 | 132/320 | 280/320 | 280/320 |
| Wrong answers among yes or no responses | 0/120 | 128/230 | 211/361 | 0/176 | 0/176 |

Both hybrids answered 176 of 192 answerable questions. Each withheld all
256 answers where evidence was insufficient, including all 64 questions
asked one second before the filing became available. A high overall score
partly reflects how often the correct response was to withhold.

## Which deals did they miss?

Three passages failed both versions’ checks before reaching the model.

- [Axon Enterprise](https://www.sec.gov/Archives/edgar/data/1069183/000162828026053646/axon-20260630.htm)
  gave the acquisition date in a clause inside a sentence about patent litigation.
  Neither version accepts that date position.
- [Realty Income](https://www.sec.gov/Archives/edgar/data/726728/000072672826000011/o-20251231.htm)
  named the target in a heading and used a short name in the following sentence.
  The date fell between those names.
- [CF Industries](https://www.sec.gov/Archives/edgar/data/1324404/000132440426000007/cf-20251231.htm)
  bought the interests it “did not already own.” The negation describes prior
  ownership. Both readers treated it as uncertainty about the purchase.

[Capital One](https://www.sec.gov/Archives/edgar/data/927628/000092762825000247/cof-20250630.htm)
reported that Discover merged into it. The original model rejected the claim.
The revised filter did not recognize “merged into” as closing language, so
it never asked the model. Changing the model question alone cannot recover
any of the four misses with these filters.

## Protocol fixed before the first run

We used all 96 buyers from the [three published studies](hybrid_nli.md) to
diagnose misses and try different ways of asking about a deal. None counts
toward the new result. Separate collectors selected 32 new buyers and 19
earlier disclosures from SEC filings. They checked company identities, former
names, deal parties and filing accessions against the earlier studies. They
did not score the new examples. The inputs stayed outside the repository
until the [first evaluation](holdout_policy.md).

| Sealed file | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `1e83e2ec1153bc39328aa07d22cab30a61ac566760e8eff735428615be289105` |
| temporal_pending.json | `c01c52341bb4c1b3c3c05b9259efc7b1305d6cffbfac4beb7fa1b2189dc133e5` |

The collectors checked excerpts against the filings and acceptance times against
the SEC indexes. Excerpts contain at most 25 words. Each closing excerpt names
the target and gives one written date. For earlier evidence they checked up to
three quarterly or annual reports per buyer in the 430 days before closing.
An absent excerpt means no earlier evidence was selected. These examples test
reading a short passage about a known buyer and target. They cannot measure
retrieval quality, performance on all filings or prior exposure during pretraining.

### What changes

Both hybrids use the same local `cross-encoder/nli-deberta-v3-small` model
at revision `fa2804872c3b4bd748f38c0185cc85775361e735` on one CPU thread.
The revised reader requires explicit closing language. It understands more forms
of dates and ownership, including “effective” and the purchase of a remaining
interest. It checks the entire sentence for uncertain terms, even after the date.

The original claim reads “Summit completed the acquisition of Orbit.”
The new claim reads “The acquisition of Orbit by Summit was completed.”
Each reader asks once per distinct eligible passage after replacing the date
with “that date.” It accepts the claim only when support scores higher than
both contradiction and neutral. Both claims name the buyer and target.
We also run the revised filters with the old wording to separate the two effects.

Code still rejects evidence accepted after the cutoff, future closings and
conflicting dates. It compares the extracted date with the inclusive deadline.
The model never sees the deadline or the expected answer in either hybrid.

### How we decide

Repeat the [same 14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
for the text rule, date-only baseline, direct model and both hybrids. At SEC
acceptance the reader must say **no** for the day before closing and **yes**
for closing day. The primary measure counts buyers where both answers are
correct on unedited evidence. Compare the two hybrids with a two-sided exact
McNemar test, counting each buyer once. The 448 trials and 320 original/edit
pairs share evidence and do not form independent samples.

Report a gain on this sample only if the revised reader gets more buyers right,
makes no additional wrong yes or no answers overall, gives no early answers
and never changes yes to no when the closing moves a day earlier at the same
deadline. Require p below 0.05 to call the primary comparison conclusive.
Report coverage, correct responses to edits, and all losses even if the test
fails. The study leaves live research decisions unchanged.

## Reproduce the run

The [frozen revision](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/5fd4ad1e5429f43930367bee00a3024b5e750302)
records the code, input hashes and decision criteria before scoring.
The [published files](../../data/evals/results/temporal-hybrid-v2/) include the
excerpts, first predictions and environment manifest. Future runs on these
buyers are regression tests. The website displays [saved counts](../../apps/web/app/lab/revised.json).

To verify the input hashes, replay the saved scores and check the website
table without downloading a model, run

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_local_nli.py
```

To rerun inference, follow the [one-time model setup](local_nli.md#reproduce-the-results)
and choose an unused output path.

```sh
HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false uv run --no-sync \
  --with torch==2.9.1 --with transformers==4.57.6 \
  python -m scripts.benchmarks.local_nli --revised \
  --input data/evals/results/temporal-hybrid-v2 --output /tmp/fdre-revised-rerun.jsonl
```

The full comparison took about 15 seconds on an Apple silicon Mac with cached
weights. The direct model ran 396 times. The revised reader reused event
judgments across deadlines and date edits, so it needed 60 distinct inputs.
A second offline run reproduced both the predictions and summary byte for
byte on the same machine. Scores may vary slightly across machines.
