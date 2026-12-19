# Separating event recognition from date comparison

## Protocol fixed before the first run

The [previous experiment](local_nli.md) found that a model often changed its answer
from yes to no when the deal closed earlier. This study asks whether that failure
persists when the model decides what happened and Python compares dates.

### New evidence

The evaluation covers 32 buyers and 13 earlier statements about pending acquisitions.
Two collection tasks prepared the excerpts separately from development, without scoring
any system. The implementer saw the counts, selection criteria and file hashes while
the cases stayed outside the repository until the first run.

The sample favors clearly dated transactions. Each closing excerpt names the target
and contains one written closing date. Each excerpt is a contiguous span of at most
25 words. Checks covered SEC filing text, company identifier, accession, form, primary
document and acceptance time. The search for earlier evidence covered up to three
10-Ks or 10-Qs per buyer in the 430 days before closing and favored dated agreements.

Both previous cohorts were available for development. The new set excludes the 64
previous buyers and their deals. The evaluator rejects repeat buyer identifiers,
issuer or target names, deal IDs and filing accessions against either cohort. We
cannot determine whether a buyer appeared in model pretraining.

| File | SHA-256 before scoring |
| --- | --- |
| temporal_acquisitions.json | `4ca2e2e8594139913b9dc9b94f9ac46b4bc256e25630764ce410b7a9076b884f` |
| temporal_pending.json | `ddb74bfc96f0215ead5e124e452980d66440417c3126817c76c59b63352f9a0a` |

### Four methods on the same cases

We rerun the text rule, date-only rule and [direct DeBERTa reader](local_nli.md#three-readers-identical-evidence)
with the same prompts and settings as before. The hybrid uses the same frozen
[local classifier](https://huggingface.co/cross-encoder/nli-deberta-v3-small/tree/fa2804872c3b4bd748f38c0185cc85775361e735).
It evaluates each eligible excerpt independently.

1. Exclude any filing accepted after the cutoff. Require the named target and
   a single valid written date no later than the filing day in New York. Require
   “on” with a date at the start or end of the clause. A statement that a deal had
   closed *by* a date gives only an upper bound.
2. Replace the date with “that date”. Exclude wording that flags uncertainty,
   agreements, negation or partial transactions. On the old public cases, even
   a confident model sometimes treated a signed agreement as a completed purchase.
3. Give the model “{buyer}: {masked excerpt}” and “{buyer} completed the acquisition
   of {target}.” Require entailment to win over contradiction and neutral. Neither
   the deadline nor the annotated date goes into the model. Reuse identical
   judgments within each buyer so changing the deadline cannot change this step.
4. If no closing survives or accepted dates disagree, return insufficient evidence.
   Otherwise answer yes when the extracted date is on or before the deadline and
   no when it is later. Only genuine excerpts can supply SEC citations.

A separate diagnostic repeats this process assuming every passage that passes the
filters describes a closing. This measures what the model adds to those filters.

### Measures and decision

Each buyer has the [original 12 trials](temporal_entailment.md#what-we-tested) and
two extra questions with a simulated distribution partnership in place of the closing.
The names and date stay the same. A partnership cannot establish an acquisition, so
both answers should be insufficient evidence. All four readers see the same 14 trials
per buyer. Comparisons with older study totals would mix different buyers and tests.

**Primary test.** With the authentic closing excerpt available, the reader must say
no for the preceding day and yes for the day of closing. Compare the hybrid to direct
DeBERTa with a two-sided exact McNemar test. Each buyer contributes one paired outcome.
Among buyers that only one reader gets right, test whether the wins split evenly.

Recommend further testing of the hybrid only if it wins more buyers than direct
DeBERTa with p below 0.05, gets more buyers right than the text rule and makes no
more incorrect yes or no calls than that rule across all trials. The study does
not change the live research panel.

**Secondary measures.** Count correct single claims, coverage, wrong definite answers,
and pairs where both the original and edited response are correct. Also count correct
yes answers after moving the closing one day earlier while keeping the deadline fixed
at the original date. These edits share evidence and templates. The sample size for
the main comparison is 32 buyers, even though there are 448 trials and 320 pairs.
