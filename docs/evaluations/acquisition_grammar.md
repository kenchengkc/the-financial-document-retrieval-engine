# Who bought what, and when?

## Protocol fixed before scoring

We compare the [previous hybrid](closing_clauses.md) with the same reader
plus grammatical analysis. We used all 160 earlier buyers and the published
fictional examples for development. No new case was used to design the reader.

### How the grammar check works

Both readers first check the filing cutoff, target and date. A filing must
have been available by the cutoff. The excerpt must contain one valid written
date no later than the filing day in New York. Each reader passes the full
wording to the same local model with the date replaced by “that date.”
The claim still names the buyer and target. Only a supported claim can
produce a yes or no. Code compares the closing date with the inclusive
deadline and withholds an answer if eligible sources conflict.

The new reader also runs a local [dependency parser](https://spacy.io/api/dependencyparser).
It links words to the words they modify. For parsing only, we replace known
names with BuyerCo and TargetCo in their original positions. This makes a
multiword name a single token. The parser sees neither the deadline nor the
actual closing date.

- Follow the date to the action it describes. A confirmation date can differ
  from the day the buyer acquired the business.
- Check the subject and object. In “Orbit was bought by Summit,” the subject
  is the target. In “Orbit bought Summit,” the subject is the buyer.
- For a merger, look for the surviving company. For a share purchase,
  check whether the modifiers indicate full or partial ownership. Distinguish
  a negated purchase from shares the buyer did not previously own.

A conflicting reading blocks the answer. A supported reading can admit a
passage for model review. If the grammar does not settle the question, the
previous checks still apply. The new reader also checks timing and ownership
qualifications before this fallback. The comparison measures the combined
change, including these safeguards. It cannot isolate the effect of the
parser weights alone.

### Frozen inputs

Independent collectors screened parties, aliases, issuer identifiers, deal
identities and accessions against all five prior cohorts. They verified short
contiguous passages, dates, forms, filing links and acceptance times against
SEC records. Each closing passage names the target and has one written
closing date. Most filings came from searches for explicit acquisition or
merger language in the first half of 2024. This selection favors clear
disclosures. For prior evidence the collectors reviewed up to three 10-K or
10-Q filings per buyer in the 430 days before closing, preferring dated
agreements. They selected 11 earlier passages for the 32 buyers. An absent
passage means no earlier evidence was selected.

An independent writer prepared 12 fictional pairs without reading the code.
Four pairs each test company roles, ownership and dates. The inputs stayed
outside the repository under the [holdout policy](holdout_policy.md).
No predictions informed selection.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `8d4964c046dcdcfcdfba374b2da0135bc4e2288f25c00d45c7f272f5ae95b783` |
| temporal_pending.json | `51300fff72d3fe586d019ec6da13cb85ba6e56748f7bbfc83f7fdb59b1067517` |
| pairs.json | `67af6a5746218c7dd09e8e406cf64cd6c4efb8996605787b30ec11cab1dbc6d1` |

Use `cross-encoder/nli-deberta-v3-small` at revision
`fa2804872c3b4bd748f38c0185cc85775361e735` on one CPU thread.
Use spaCy 3.8.21 with the [English small model 3.8.0](https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.8.0)
and only its token representations and dependency parser. The model wheel
has SHA-256 `1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85`.
Reuse identical model scores for both readers. Save the parse trees and model
scores so regression tests can replay decisions without either model.

### How we decide

Use the [same 14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run).
The primary outcome counts buyers where both answers on the actual filing
are correct at acceptance time. The answer must be no for the previous day
and yes for closing day. Compare the two readers using a two-sided exact
McNemar test with one paired result per buyer. The 448 trials and 320
original/edit pairs share evidence and are not independent observations.

Require more wins than losses, no increase in wrong yes or no answers, no
answers before disclosure and no yes-to-no changes after moving the closing
earlier at a fixed deadline to call the sample result an improvement. Require
p below 0.05 for a conclusive primary comparison. Also report coverage,
individual errors and paired accuracy.

Score each fictional passage separately at the October 13, 2023 deadline
with an October 24 cutoff. A pair passes only if the reader confirms the
purchase and withholds on the other passage. Report these results separately.
Any new false confirmation blocks adoption. Publish the first results even
if the method loses. Live research decisions stay unchanged.
