# Was the company the target of the purchase?

## Protocol fixed before scoring

Compare the [purchase scope reader](acquisition_scope.md) at
`9c8dfb14628aac52e36d8004d5b83902764fb530` with a check for related
transactions. For example, a company can own the property being sold.
A right to make an offer can cover all the shares. A payment for a
purchase can have a different date from the closing. In each case the
new check looks for the link between the completed action and its object.
It can withhold an answer. It cannot certify a closing by itself.

The check uses the existing company markers. It keeps the model input,
classifier and date comparison unchanged. Use the same local model
`cross-encoder/nli-deberta-v3-small`, revision
`fa2804872c3b4bd748f38c0185cc85775361e735`, on one CPU thread.
Hide the date in the passage, reuse identical inputs, check disclosure
time and compare the closing date with the inclusive deadline in code.

### Decision

- **Development.** Fix the three false confirmations on the
  [previous pairs](../../data/evals/results/temporal-hybrid-v9/pairs.json).
  Keep every supported purchase recognized on earlier pairs and every
  correct answer on the 352 earlier buyers.
- **Primary test.** Count false confirmations on the unsupported side of
  48 new fictional pairs, one observation per pair. Report how many
  supported purchases each reader recognized. Passing a pair requires
  yes on the supported side and insufficient evidence on the other.
  Use a two-sided exact McNemar test on changes in false confirmations.
- **Time checks.** Follow the [previous protocol](acquisition_scope.md#what-counts-as-improvement).
  Ask both sides about October 13, 2023 at the October 24 midnight UTC
  cutoff. Ask about the previous day, then move the event back one day
  at that deadline. Every recognized event must give yes, no, yes.
  Require no answer one second before the evidence is available.
- **Coverage.** Use the [14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
  on 32 new buyers. Check no for the day before the closing and yes on
  closing day at filing acceptance. Compare buyers with both answers
  right using the same paired test. Report coverage, errors, dates and
  citations across all 448 trials. These include removal, paraphrase,
  plan, partnership and earlier-closing edits.

Keep the change only if new false confirmations fall without adding any,
losing a recognized purchase, losing a passed pair or losing a correct
filing answer. Require no increase in wrong filing answers, no early
answers, no yes-to-no reversals after an earlier close and all development
and time checks above. Report a difference as conclusive only for
p < 0.05. Publish the first run regardless of the outcome.

### Inputs reserved for the comparison

An independent collector screened both parties, aliases, identifiers,
deals and 490 previous accessions against all 11 earlier groups. Each
excerpt contains at most 25 consecutive words verified against the
primary SEC document, issuer, form and acceptance time. The closing
sample has 21 quarterly and 11 annual reports. The collector reviewed
81 earlier reports, up to three per buyer in the 430 days before closing,
preferring dated agreements. Sixteen earlier passages were selected.
Missing earlier evidence means none was selected.

The filings favor explicit disclosures and include asset purchases.
They test whether a reported deal closed on evidence already selected.
They cannot tell us how often a search would find the right evidence or
how often the errors occur in real filings.

An independent writer prepared 12 pairs each on property ownership,
acquisition rights, payment dates and other changes in meaning. The
writer checked invented names against the repository without seeing
prior examples, scoring code or outputs.

The [holdout policy](holdout_policy.md) applies. These inputs stayed
private until the scoring code and protocol were committed. Unseen
means new to the implementation team. We cannot establish which
companies the model saw in training.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `6771b9a7768399ba5072a0ce82f2c4ce062f6e8b3c9b7fa51f85b173efd2bac4` |
| temporal_pending.json | `e587b195d818044d1132d631704a0f260042cc3ae530f2880da567ddc995d043` |
| pairs.json | `248c91d2c7834f71289c3cbb5237dfbb39243277311cd0d62e07461a2156f85c` |
