# Can a small model tell when an acquisition closed?

## Protocol fixed before the first run

The main question is whether a reader can distinguish two claims about the same
transaction. With the original closing disclosure available, the reader must say
**no** when asked about the day before closing and **yes** when asked about the
day of closing. A buyer earns one point only if both answers are correct.
This prevents an always-yes system from earning half the points on the main test.

### Companies and evidence

Two separate data collection tasks assembled 32 closing excerpts and 10 earlier
disclosures. The benchmark implementer received file hashes, counts and selection
criteria before scoring. The cases stayed in a private directory outside the
repository. Data collection used no predictions from the three systems.

Each closing passage is a contiguous span of at most 25 words from a 10-K or 10-Q.
It names the target and states a single closing date. The source checks covered
the SEC company identifier, primary filing, form, accession and acceptance time.
For earlier statements about planned deals the search covered up to three reports
within 430 days before closing. The sample favors explicit dates and direct wording.

The new buyers must be distinct from each other and from **both** groups in the
[original acquisition pilot](temporal_entailment.md). The comparison also excludes
overlapping target names, deal IDs and filing accessions. New means unseen in this
experiment. The evaluation cannot establish what a pretrained model saw in training.

The SHA-256 digests below identify the exact files for version 1.

| Input | Digest |
| --- | --- |
| temporal_acquisitions.json | `c3884889bdc689b54eb96435a87ec3f86992a989954079b5a7557851238db341` |
| temporal_pending.json | `d334ba0f7410415235cb7f4c6114818c3c2afe1932d6668b05f9453586d88ab5` |

### Three readers, identical evidence

The [existing rules](../../src/fdre/research/temporal_entailment.py) stay fixed.
One looks for wording that confirms completion. The other takes a date in a
passage naming the target as the closing date. The [trial generator](../../src/fdre/evals/temporal_entailment.py)
gives all three methods the same eligible passages. The SEC acceptance time is
inclusive. Empty evidence always gives insufficient evidence and skips inference.

The third reader is [DeBERTa v3 small](https://huggingface.co/cross-encoder/nli-deberta-v3-small)
at revision `fa2804872c3b4bd748f38c0185cc85775361e735`. It runs on one CPU thread
with its original weights. We use its three-way natural language inference task
directly, without training, a confidence threshold or a separate date calculator.

- The premise starts with the buyer name and a colon, followed by the eligible
  excerpts joined by a space, oldest first.
- The claim is “{buyer} had acquired {target} by {Month D, YYYY}.”
- The highest score wins. Contradiction maps to no, entailment to yes and neutral
  to insufficient evidence, in that order for ties. The stored scores are raw
  softmax probabilities. We make no claim that they are calibrated.
- The model never receives the answer key, intervention name, cutoff timestamp or
  annotated closing date as a separate feature. An oversized input stops the run.

### Scoring and decision

The primary comparison is the model against the text rule, with one paired outcome
per buyer. We use the two-sided exact McNemar test. Among buyers where only one
method got both dates right, we test whether the wins split evenly. We would
recommend further testing of a replacement only if the model wins more buyers,
the p-value is below 0.05 and it makes no more incorrect yes or no calls across
all trials. Otherwise we retain the current rule. No outcome changes live search.

Secondary measures are descriptive. We count correct individual claims at filing,
accuracy across the [same 12 trials per deal](temporal_entailment.md#what-we-tested),
how often each original and edited answer are both right, and incorrect answers
among definite calls. We also check how often a reader keeps the same answer when
the date changes. The 384 trials and 256 edited pairs reuse 32 deals. Treating
them as independent observations would exaggerate the amount of evidence.
