# What did the buyer acquire?

## Second protocol fixed before scoring

The [first comparison](acquisition_transfers.md) passed the adoption rule
by one fictional pair and made no gains on the filings. It also exposed
errors that the two readers shared. We used those results to design a
second test on different companies. We keep the original
[payment-aware hybrid](acquisition_payments.md) as the baseline in both
comparisons. We never pool the two samples.

### What changes

The revised reader still checks for a dated transfer between the named
parties. When matching the sentence structure it treats a complete
purchase of equity as a purchase of the business. It recognizes common
legal suffixes, short quoted names and prices. The model still reads the
whole passage with the date hidden.

The reader checks the object of the purchase before consulting the model.
Buying all of a company's bonds or paying for an option does not establish
ownership of the business. If the only date follows a separate installment
payment, the reader withholds the closing date. When the date directly
follows the purchase, a later payment need not disqualify it.

Use the [same local model, date checks and measures](acquisition_transfers.md#protocol-fixed-before-scoring)
as in the first run. Pin `cross-encoder/nli-deberta-v3-small` at
`fa2804872c3b4bd748f38c0185cc85775361e735` on one CPU thread. Reuse scores
for identical model inputs.

### Decision

Measure each new buyer once. The primary filing outcome requires a
correct no for the day before the close and a correct yes for closing
day at filing acceptance. Use the two-sided exact McNemar test. A p-value
below 0.05 is required to call the filing difference conclusive.

Separately count new fictional pairs where the reader confirms only the
supported purchase. Include eight active, eight passive or seller-led,
eight payment and eight timing or scope pairs. Use the same October 13,
2023 deadline and October 24 midnight UTC cutoff. Repeat the previous-day,
earlier-closing and pre-disclosure checks on both sides. Score the two
previous fictional sets separately as development results.

Require more new filing wins than losses or more new fictional pairs
passed, with no decline on either measure. Preserve every correctly
answered filing question and every recognized positive in the new pairs.
Require no new false confirmations, no increase in wrong filing answers,
no early answers and no reversals after moving a closing earlier. A
recognized purchase must still yield yes on closing day, no for the day
before and yes after moving the closing back to that day. Publish all
results and report any weaknesses, including inconclusive gains.

### Second set of frozen inputs

Independent collectors screened buyer and target names, stored aliases,
company identifiers, deals and filing accessions against nine earlier sets
(288 buyers). They used the previous search strategy and verified each
contiguous excerpt against the primary SEC document, including the form,
issuer and filing acceptance time. Each closing passage includes the
target and one written closing date. The selection favors explicit
disclosures. The benchmark measures answers on selected evidence, not the
ability to find that evidence through search.

Collectors checked up to three earlier 10-K or 10-Q filings within 430 days
before each closing, preferring dated agreements. They selected ten
earlier disclosures. Each excerpt has at most 25 words. A separate writer
prepared 32 fictional pairs without consulting implementation or results.
The [holdout policy](holdout_policy.md) applies. All three files stayed
private until the scoring code and protocol were committed. New means
unseen by the implementation team. We cannot establish which names the
model saw during training.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `4188fb1723454ba1b3fb4cad2e029b8418778b0f92c5b9b81d09c2dd4dd9dd5f` |
| temporal_pending.json | `9d59c4c29401199b6af9ab199859c5f51b4931b36a6d174a9d3ab8378b9bef72` |
| pairs.json | `3837707ffe4e0c4f9093595818b5db2a5f6255a16eb5d91aadb20b3f630dd079` |

## Reproduce the results

The [first study](acquisition_transfers.md) uses `--transfer` on v7.
The second uses `--ownership` on v8. Both use the same cached model.
