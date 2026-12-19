# Which sentence dates the purchase?

**The first change recovered 14 of 21 missed purchases, but it barely helped
on new examples.** We kept that result, revised how the reader identifies
what changed hands, and reserved a [second sample](acquisition_ownership.md)
for the revised reader.

## First results

| Measure | Previous hybrid | Dated transfers |
| --- | ---: | ---: |
| Earlier fictional pairs passed | 3/24 | 17/24 |
| New fictional pairs passed | 4/32 | 5/32 |
| New purchases recognized | 9/32 | 10/32 |
| False confirmations on new pairs | 6/32 | 6/32 |
| Both dates correct on new filings | 21/32 | 21/32 |
| Answerable filing questions answered | 146/192 | 146/192 |
| Wrong filing answers | 0/146 | 0/146 |
| Answers before disclosure | 0/64 | 0/64 |
| Reversals after moving the closing earlier | 0/21 | 0/21 |
| Original and edited question both correct | 208/320 | 208/320 |
| Correct across all filing trials | 402/448 | 402/448 |

The [development results](../../data/evals/results/temporal-hybrid-v7/development_results.json)
include active purchases, sales to the proposed buyer and passages with
a separate payment. Seven missed purchases remained. For example, a
payment followed by a reference to a purchase can leave the buyer unclear.
In another example, the model rejected a sale even though it named the buyer.

On the [new fictional pairs](../../data/evals/results/temporal-hybrid-v7/pairs.json)
the only gain came from a refund after a purchase. The readers passed four
active pairs each. The new reader passed one additional payment pair.
Neither passed a passive or timing pair. The [saved answers](../../data/evals/results/temporal-hybrid-v7/pair_results.json)
changed consistently with the deadline for every purchase the readers
recognized. That can happen even with the wrong event. Both used the date
of a later installment as the closing date. Other false confirmations
involved presses, trademarks, bonds, an option and pledged collateral.

Both readers returned the same [filing decisions, dates and citations](../../data/evals/results/temporal-hybrid-v7/first_run.jsonl)
(p = 1). Eleven deals went unanswered. Several filings used longer
descriptions of equity or added a legal name or price after the target.
The sample also includes asset purchases, so its labels cover a broader
range of transactions than whole-company transfers.

The [frozen revision](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/937461cd7058fe793580e33cfab22316776f6c5b)
and [manifest](../../data/evals/results/temporal-hybrid-v7/manifest.json)
identify the first run. The model had access to neither deadline
when reading the masked passage. The first sample became development
data after scoring. [Replay both comparisons](acquisition_ownership.md#reproduce-the-results).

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
