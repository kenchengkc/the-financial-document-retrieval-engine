# Which sentence dates the purchase?

## Protocol fixed before scoring

The [payment check](acquisition_payments.md) recognized three purchases
in 24 fictional examples. It filtered out the other 21 before the local
model read them. Those examples and all 256 earlier buyers are development
data. We use new companies and independently written pairs to measure how
well the change carries over.

### What changes

Keep the payment-aware hybrid as the baseline. The candidate keeps its
decisions and checks an additional sentence structure when the existing
rules cannot establish a closing. It looks for a completed transfer of a
whole business, a named buyer or issuer reference, and a date attached
to the transfer. “Delta sold Orbit to Summit” and “Summit purchased Orbit”
name the same buyer. “Summit purchased Orbit and paid Delta on Friday”
can date the payment alone.

For the structure check only, replace known company names with markers.
Recognize active purchases, purchases in the passive voice, whole ownership
transfers and sales to an explicit buyer. Permit a price or a separate
payment clause. A sale qualifies only if the direction is explicit.
Keep the restrictions on partial ownership, plans, conflicting dates,
the identity of a seller or payment recipient and filing availability.
The extra check cannot override the model.

Both readers pass the whole excerpt to the same model with the date
replaced by “that date.” Use `cross-encoder/nli-deberta-v3-small` at
revision `fa2804872c3b4bd748f38c0185cc85775361e735` on one CPU thread.
Reuse identical inputs. Code checks the filing cutoff, rejects dates
after disclosure and compares the event with the inclusive deadline.

### What counts as improvement

- **Primary event test.** Use 32 new fictional pairs. Eight cover active
  purchases, eight passive or seller-led statements, eight purchases with
  payment details and eight timing or scope changes. A pair passes when
  the reader confirms the purchase and withholds on the altered sentence.
  Count correct purchases and false confirmations separately.
- **Timing on the same pairs.** The deadline is October 13, 2023. Make the
  evidence available at midnight UTC on October 24. Ask again with an
  October 12 deadline, then move the event back one day while holding that
  deadline fixed. A recognized purchase must give yes, no, yes in that
  order. Check that neither side yields an answer a second before the
  evidence becomes available. Repeat on the 24 development pairs.
- **Coverage on new filings.** Use the [14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
  on 32 new buyers. Ask about the day before closing and closing day just
  before and at filing acceptance. At filing also remove the passage,
  change the acquisition to a plan or partnership, reword it or move the
  closing earlier. Compare both original answers correct per buyer with
  a two-sided exact McNemar test. Count each company once. The 448 trials
  share evidence. Report coverage, errors and original/edit accuracy.

Adopt the candidate in the research reader if it recovers earlier misses
and passes more new pairs without losing any correct positive or adding a
false confirmation. Require no loss of correct filing answers, no increase
in wrong answers, no early answers and no reversals from yes to no when
the close moves earlier. Report a filing gain as conclusive only for a
paired p-value below 0.05. Publish the first results either way.

### Frozen inputs

Independent collectors screened parties, retained aliases, issuer
identifiers, deals and filings against all eight earlier groups. They
used retained originals and focused SEC searches, then verified the
primary documents, forms and acceptance times. Each closing excerpt
names a target and one explicit closing date. This selection favors
clear disclosures and cannot tell us how common each phrasing is.

For each buyer they reviewed up to three earlier 10-K or 10-Q filings
within 430 days before closing, preferring dated agreements. They selected
11 earlier passages. An absent passage means none was selected. Each
excerpt has at most 25 consecutive words.

An independent writer prepared the fictional pairs without consulting
the code, previous pairs or predictions. All new cases stayed outside
the repository under the [holdout policy](holdout_policy.md). No model
outputs informed selection. Unseen refers to this evaluation. We cannot
rule out exposure to the companies during model training.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `74f40b96d20f7572d32dd0a6ce5bf4227ff0b0810c43a7379601bd9125cbe567` |
| temporal_pending.json | `c70d1795cc78fed23e411987c1a40c0a3d827b8d68589907fa6ae6aa343b81c4` |
| pairs.json | `a39bae51b52c5ad723e28e29270819d969dccd7791dd0af8fb33a8390bf048d1` |
