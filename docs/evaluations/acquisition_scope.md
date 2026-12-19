# What did the filing actually date?

## Protocol fixed before scoring

Compare the current [dated transfer reader](acquisition_transfers.md) with
a check on the object and timing of the purchase. Both use the same
sentence with its date hidden and the same local model,
`cross-encoder/nli-deberta-v3-small` at
`fa2804872c3b4bd748f38c0185cc85775361e735`. Run on one CPU thread and
reuse identical model inputs. Code still checks availability, rejects a
closing after disclosure and compares dates. Keep the earlier
[ownership experiment](acquisition_ownership.md) separate.

The new check can withhold an answer. It cannot confirm a purchase on
its own. For example, buying a company's notes does not mean buying the
company. A later installment can have its own date. Read the object in
active and passive sentences and in phrases like “the acquisition of.”
Distinguish buying an option from exercising one and closing the purchase.

The filing labels include asset deals. They measure whether the reported
transaction closed, even for purchases of a business through its assets
or a completed acquisition of product rights. A positive result on this
set cannot establish full legal ownership of the company. Leave every
earlier label unchanged.

### What counts as improvement

1. **Development checks.** Stop the six false confirmations on the
   [earlier pairs](../../data/evals/results/temporal-hybrid-v7/pairs.json)
   and preserve all supported purchases the reader recognized. Check all
   320 earlier buyers and the published fictional pairs for regressions.
2. **Primary test.** Count false confirmations on the unsupported side of
   32 new fictional pairs. A pair passes only if the supported side yields
   yes and the other side yields insufficient evidence. Report correct
   positives and both sides together so withholding every answer cannot
   improve the result. Run a two-sided exact McNemar test on the changes
   in false confirmations, counting each pair once.
3. **Timing.** Repeat each side with the previous day's deadline, then move
   the event one day earlier at that deadline. Every recognized purchase
   must give yes, no, yes. Check for no answer a second before disclosure.
   The original deadline is October 13, 2023 and the cutoff is midnight
   UTC on October 24. A consistent sequence alone cannot validate which
   event the date describes.
4. **Filing coverage.** Use the [same 14 trials per new buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
   on 32 buyers. The original answers must be no for the day before
   closing and yes for closing day when the filing becomes available.
   Compare buyers with both answers correct using the same paired test.
   Report errors and coverage over 448 trials, including edits that remove,
   reword or move the closing, turn it into a plan or replace the deal
   with a partnership. Check dates and citations on answered questions.

Adopt the candidate only if false confirmations fall on new pairs with
no new false confirmations, no loss of any recognized positive or passed
pair, and no loss of a correct filing answer. Require no increase in wrong
filing answers, no early answers and no reversals after moving the closing
earlier. Require the development and timing checks above. Use p < 0.05
for a statistically conclusive difference. Publish the first run either way.

### Frozen inputs

An independent collector checked names, issuer aliases, both parties,
identifiers, deals and 441 accessions against the ten prior groups. The
collector used retained documents and focused SEC searches. Each excerpt
is at most 25 consecutive words verified against its primary document,
form, issuer and acceptance time. Each closing names a target and gives
one written date. The selection favors clear disclosures and includes
31 quarterly reports and one annual report. This measures decisions
on selected passages. It does not measure search quality.

The collector reviewed up to three earlier 10-K or 10-Q filings within
430 days before each closing, preferring dated agreements. Of 70 reports
reviewed, 17 supplied an earlier excerpt. Missing evidence means none was
selected. An independent writer prepared eight fictional pairs each on
assets, rights, payment dates and other changes in meaning, without seeing
the code, earlier pairs or predictions. The names are new to the benchmark.

All three files stayed outside the repository until the scoring code
and protocol were committed under the [holdout policy](holdout_policy.md).
Unseen refers to the implementation team. We cannot rule out model
exposure during training.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `21c4bd9c1e64253831c8d35423f807b95b369624fe1480db4fb7caea1e779da5` |
| temporal_pending.json | `98cf942c7d539dc07b6f93f4a4f28f435c7821269a789532ce637f02d1442471` |
| pairs.json | `d45e483ce048e29cc7a44f24b68e88e8fdce5c3db92781f946c9c1af09d404af` |
