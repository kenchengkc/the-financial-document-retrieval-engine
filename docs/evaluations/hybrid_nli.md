# Separating event recognition from date comparison

[See the comparison](https://thefdre.com/lab#hybrid-comparison) ·
[Inspect the predictions](../../data/evals/results/temporal-hybrid-v1/first_run.jsonl) ·
[Reproduce the run](#reproduce-the-run)

**The hybrid avoided the date reversals but fell short on the primary test.**
Given an actual closing disclosure, direct DeBERTa answered both date questions
correctly for 27 buyers. The hybrid did so for 24. Only the hybrid passed for five
buyers and only direct DeBERTa passed for eight. The paired test gave p = 0.581.
The difference is inconclusive. We kept the live research panel unchanged.

## What changed when the closing moved earlier?

Take [Ciena's purchase of Nubis Communications](https://www.sec.gov/Archives/edgar/data/936395/000162828025056698/cien-20251101.htm).
The report gives October 7, 2025 as the closing date. Both readers said yes when
asked if Ciena had bought Nubis by October 7. We then changed the passage to say
October 6 and asked the same question. Direct DeBERTa switched to no. The hybrid
reused the same event judgment and compared October 6 with October 7, so it kept yes.

This edit made direct DeBERTa switch from yes to no for 30 of 32 buyers. The
hybrid kept 24 correct yes answers and withheld the other eight both times.
A reversal is impossible by design when the only change is the date and the
same passage still qualifies. The question is how often the system can identify
the event in the first place.

| Measure | Text rule | Date only | Direct DeBERTa | Hybrid |
| --- | ---: | ---: | ---: | ---: |
| Both dates correct on original evidence | 15/32 | 24/32 | 27/32 | 24/32 |
| Individual dates correct at filing | 30/64 | 48/64 | 59/64 | 48/64 |
| Correct yes after moving closing earlier | 15/32 | 24/32 | 2/32 | 24/32 |
| Correctly withheld on simulated partnerships | 64/64 | 16/64 | 30/64 | 64/64 |
| Correct across all trials | 380/448 | 272/448 | 263/448 | 414/448 |
| Both original and edit correct | 150/320 | 144/320 | 151/320 | 240/320 |
| Wrong answers among yes or no responses | 0/124 | 128/272 | 185/334 | 0/158 |

The hybrid answered 158 of 192 answerable questions. Its 34 misses were all
decisions to withhold. The other 256 questions required insufficient evidence,
including 76 with no available passage. Overall accuracy gives credit for those
decisions. It also gives substantial weight to the repeated editing templates.

## What did the model add?

We ran the same date code and filters with the model check removed. That version
got both dates right for 27 buyers but treated 62 of 64 partnership examples as
evidence of a closing. The hybrid rejected all 64. Without the partnership
examples, the filters alone got 362 of 384 trials right and the hybrid got 350.
Much of the hybrid's advantage here depends on a single artificial control.

Of the eight real closings the hybrid missed, five never reached the model.
For example, [Huntington](https://www.sec.gov/Archives/edgar/data/49196/000004919626000066/hban-20260630.htm)
used “Effective” to introduce the date. The filter requires “on”. The model
missed the other three, including [Analog Devices](https://www.sec.gov/Archives/edgar/data/6281/000000628126000073/adi-20260801.htm),
which described acquiring all voting interests. The filters are deliberately
conservative and can mistake an abbreviation for a sentence boundary. A stronger
test would include real, dated disclosures of other events and more varied
closing language.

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

## Reproduce the run

The [frozen revision](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/0fb756c055dde7bf0e828c3fdbf053cc2cca1a5b)
records the protocol, code and input hashes before scoring. The [published files](../../data/evals/results/temporal-hybrid-v1/)
include the two excerpt sets, first predictions and environment manifest. These
buyers are now public benchmark cases. Future evaluations on them are reruns.

After [setting up the project](../../CONTRIBUTING.md#python-environment), verify the
saved scores and the website table without installing model packages.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_local_nli.py
```

For actual inference, follow the [one-time model download](local_nli.md#reproduce-the-results)
if the weights are missing. From the repository root, choose a new output file.

```sh
HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false uv run --no-sync \
  --with torch==2.9.1 --with transformers==4.57.6 \
  python -m scripts.benchmarks.local_nli --hybrid \
  --input data/evals/results/temporal-hybrid-v1 --output /tmp/fdre-hybrid-rerun.jsonl
```

Each output row records eligible accessions, the direct reader's input hash and
scores, the hybrid's masked input hashes and scores, the extracted date and the
decision with the model check removed. The original report stays intact if you
try to reuse an output path.

The comparison took about 15 seconds on an Apple silicon Mac with cached weights.
The direct reader ran 372 times. The hybrid needed 89 distinct calls because it
reused event judgments within a buyer. A second local run matched the original
predictions and summary byte for byte. Other hardware can produce slightly
different scores. The website loads only the [saved counts](../../apps/web/app/lab/hybrid.json).
