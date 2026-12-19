# Did the filing name the buyer or the seller?

## Protocol fixed before scoring

“Orbit was acquired **by** Summit” identifies Summit as the buyer.
“Orbit was acquired **from** Summit” identifies Summit as the seller.
The second sentence cannot tell us whether Summit bought Orbit by a given
date. The right response is **insufficient evidence**. A **no** would say
we know the purchase closed after the deadline.

Compare the [clause-based hybrid](closing_clauses.md) with the same reader
plus one check for the seller. The [parser study](acquisition_grammar.md)
lost coverage, so neither reader in this comparison uses it. A passage that
identifies the proposed buyer as the source of the purchase is ineligible.
Other eligible passages can still support an answer. The check cannot
confirm a purchase on its own.

Both readers use the same local DeBERTa model to check the event with the
date hidden. Use one CPU thread, shared scores for identical inputs and
`cross-encoder/nli-deberta-v3-small` at revision
`fa2804872c3b4bd748f38c0185cc85775361e735`. Code checks filing availability,
rejects dates after disclosure and compares the closing day with the
inclusive deadline. Eligible passages with conflicting dates require an
abstention.

### What counts as a fix

1. **Direction.** For each of the 32 new buyer and target names, generate
   “Effective October 13, 2023, [target] was acquired by [buyer].” Replace
   only “by” with “from” for the second sentence. The primary measure counts
   pairs where the reader says yes on “by” and withholds on “from.” Report
   false buyer confirmations and correct positive answers separately.
   These are synthetic controls using one template, separate from the filings.
2. **Other wording.** Score 24 independently written fictional pairs using
   the same rule. Eight use passive wording, eight use active wording and
   eight name both parties with “by” and “from.” Both sets of pairs use
   October 13, 2023 as the deadline and October 24 at midnight UTC as the
   evidence cutoff. They have no filing citations.
3. **Coverage and timing.** Keep the [14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
   on the new SEC sample. Check the day before closing and the closing day
   just before and at filing acceptance. At acceptance also remove the
   passage, change the deal to a plan, reword it, move the close one day
   earlier or substitute a partnership. Report both dates correct on
   original filings, coverage of answerable questions, wrong answers,
   early answers, reversals and accuracy on original/edit pairs. Compare
   both dates correct using the two-sided exact McNemar test, counting
   each buyer once. The 448 trials share evidence.

Adopt the seller check in the research reader only if it fixes the known
error, passes more one-word pairs and makes fewer false confirmations there.
Require no new false confirmations or lost positive answers on either set
of pairs. Preserve every correct yes or no on the filing trials, with no
increase in wrong answers, no answers before disclosure and no changes
from yes to no when the closing moves earlier. Publish the first results
even if a check fails. A tie on filings cannot establish a broader gain.

### Frozen inputs

Independent collectors checked the buyers, targets, aliases, issuer
identifiers, deals and filing accessions against all six previous groups
(192 buyers). They verified each short passage against SEC records,
including the issuer, form and acceptance time. Closing passages name
the target and contain one written closing date. The sample favors
explicit acquisitions and mergers in filings from the first half of 2024.
For each buyer the collectors reviewed up to three earlier 10-K or 10-Q
filings within 430 days before closing, preferring dated agreements.
They found nine earlier passages. All excerpts have at most 25 words.
Missing earlier evidence means no passage was selected.

The fictional pairs came from a separate writer. All three inputs stayed
outside the repository under the [holdout policy](holdout_policy.md).
No model outputs informed selection. The previous 192 buyers and published
examples were available for development. Unseen here refers to this
evaluation. We cannot rule out exposure during model training.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `509d0348b465b1a78c9e1bdc29ba0262cfe4b5f3a488111949b8e682b8e05823` |
| temporal_pending.json | `73c721025ad495716bf776452f919b5d5240912e8d4f7b5d15106895a1cded60` |
| pairs.json | `c15f17802f07bc5ba86c6932fbe2eb90036a5a4e951f9ec9d1ba13f46fa7d1f3` |
