# Which transaction does the date describe?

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
