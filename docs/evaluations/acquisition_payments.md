# Who bought the company and who got paid?

## Protocol fixed before scoring

“Summit received payment when Delta bought Orbit” gives us evidence that
Delta bought Orbit. It leaves a question about Summit buying Orbit
unanswered. The [previous reader](acquisition_direction.md) confused
those roles even after it learned to check the seller named after “from.”

Compare that reader with the same hybrid plus a payment check. When the
proposed buyer appears as a recipient, look for a separate link between
that company, the purchase and the target. A buyer can receive cash too,
for example a refund. Withhold on a receipt alone. A date on a later
payment cannot establish the closing day.

Both readers check the filing cutoff and require one valid written date
no later than disclosure. They replace it with “that date” before asking
the same local model whether the named buyer acquired the target. Code
compares dates and withholds an answer when eligible passages disagree.
Use `cross-encoder/nli-deberta-v3-small` at revision
`fa2804872c3b4bd748f38c0185cc85775361e735` on one CPU thread, with shared
scores for identical inputs. The new rule can exclude evidence. It cannot
confirm a deal.

### Measures and decision

1. **Swapped names.** For each new issuer A and target T, take B from
   the next record, wrapping around at the end. Write “B received payment
   in full when A bought T on October 13, 2023.” Swap A and B in the
   second sentence. Ask about A both times. The primary measure counts
   pairs where the reader confirms the first purchase and withholds on
   the second. Count false confirmations and correct positives separately.
   This tests one sentence structure with 32 sets of names.
2. **Varied wording.** Use the same scoring rule on 24 independent
   fictional pairs. Eight use active wording, eight use passive wording
   and eight vary the relationship between a payment and a purchase.
   In both sets of synthetic pairs use October 13, 2023 as the deadline
   and October 24 at midnight UTC as the evidence cutoff. Neither set
   represents claims from filings.
3. **Filing coverage and dates.** Run the [same 14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
   on the SEC sample. Ask about the day before closing and closing day,
   just before and at acceptance. Also test removing the closing passage,
   replacing it with a plan or partnership, rewording the deal and moving
   the close one day earlier. Compare both original answers correct at
   filing with a two-sided exact McNemar test, counting each buyer once.
   Report answerable questions answered, wrong answers, early answers,
   date reversals and accuracy on original/edit pairs. Trials share
   evidence. The 448 answers are not independent observations.

Keep the check in the research reader only if it corrects the original
mistake, passes more swapped pairs and reduces false confirmations there.
Require no new false confirmations or lost positive answers in either
set of pairs. Preserve all correct yes or no answers on filing trials.
Allow no increase in wrong answers, no answers before disclosure and no
yes changing to no when the close moves earlier. Publish all results
even if a condition fails. A tie on the filings cannot establish an
improvement in filing accuracy.

### Frozen inputs

Independent collectors checked the 32 new buyers, targets, aliases,
company identifiers, deals and accessions against all seven previous
groups (224 buyers). They verified the excerpts, issuer, form, filing
links and acceptance times against SEC records. Each closing excerpt
names the target and has one written closing date. The sample favors
clear disclosures that name a buyer or state the price.

Collectors reviewed up to three earlier 10-K or 10-Q filings per buyer
within 430 days before closing, preferring dated agreements. Ten earlier
passages qualified. A missing passage means no earlier evidence was
selected. All excerpts have at most 25 consecutive words.

A separate writer prepared the fictional pairs. The inputs stayed outside
the repository until the scoring code and protocol were committed, under
the [holdout policy](holdout_policy.md). Selection used no model outputs.
Unseen means new to this evaluation. Model training exposure is unknown.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `42a2ae15d291614a3d4e63d0ca6ead5d0b7f6aa886734d2def3e9c414ef9047f` |
| temporal_pending.json | `0a870ae877d1bcb939ce9d4ca79bc0ab7635c2f40bfe956b5b2035004d39d212` |
| pairs.json | `0faa5a80d043daa64bc753c8652eb626ddcab4481c7d5adb54327daf0c0cb930` |
