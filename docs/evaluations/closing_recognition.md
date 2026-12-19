# Recognizing more acquisitions without changing date comparisons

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
