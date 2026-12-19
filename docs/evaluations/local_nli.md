# Can a small model tell when an acquisition closed?

[See the comparison in the lab](https://thefdre.com/lab#model-comparison) ·
[Inspect the frozen predictions](../../data/evals/results/temporal-nli-v1/first_run.jsonl) ·
[Reproduce the results](#reproduce-the-results)

**We kept the text rule.** DeBERTa got both dates right for one more buyer
than the text rule. It also gave 117 wrong yes or no answers across the full test.
The text rule gave fewer answers and made no such errors on this sample.

## First run on 32 new buyers

| Test | Text rule | Date only | DeBERTa v3 small |
| --- | ---: | ---: | ---: |
| Both dates correct with the original closing disclosure | 21/32 | 29/32 | 22/32 |
| Individual claims correct with that disclosure | 42/64 | 58/64 | 54/64 |
| Correct across all trials, including decisions to withhold | 340/384 | 296/384 | 265/384 |
| Original and edited answer both correct | 168/256 | 174/256 | 129/256 |
| Wrong answers among yes or no responses | 0/148 | 70/244 | 117/265 |

Six buyers passed the main test only with DeBERTa when comparing it to the text rule.
Five passed only with the rule. The exact paired test gave **p = 1.0**. The difference
is too small to establish a winner on the main test. The date-only rule did best on
clear closing disclosures, but frequently mistook a plan for a completed transaction.

The 384 trials include 192 with enough evidence to answer. The text rule missed
44 of those. The model made 42 mistakes on answerable trials and gave two uncertain
answers. It also gave 75 definite answers where the evidence was insufficient.
All three methods got the 88 empty-evidence trials right by construction.

## Where the answers changed

- **Unfamiliar wording.** [Dover's 10-K](https://www.sec.gov/Archives/edgar/data/29905/000002990526000009/dov-20251231.htm)
  described buying 100% of the equity in Site IQ. The model got both dates right.
  The text rule missed the acquisition and withheld both answers.
- **Moving the closing earlier.** [EMCOR's 10-K](https://www.sec.gov/Archives/edgar/data/105634/000010563426000025/eme-20251231.htm)
  places the Miller Electric closing on February 3, 2025. Asked whether it had closed
  by February 3, the model said yes. We changed the passage to February 2 and kept
  the same question. The model now said no. This reversal happened for **28 of 32**
  buyers. It is consistent with matching dates too literally. The experiment does
  not establish how the model represents time internally.
- **Plans.** The model answered yes for all 32 buyers when the simulated passage
  only said the buyer expected to close on the date in question. Across both dates,
  the text rule withheld all 64 answers, the date-only rule withheld six and the
  model withheld one. This test uses one template, so it cannot measure performance
  across the full range of forward-looking language in filings.

The first run used the [frozen code and protocol](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/3238bb9518ce047516aa20f05dbe143d3ef5c8f4).
The data and answer keys are now public. Future comparisons on these files are
reruns. A new claim about unseen companies requires a new set of buyers.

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

## Reproduce the results

The [frozen files](../../data/evals/results/temporal-nli-v1/) contain the source
records, predictions and a manifest with the exact revisions, environment and hashes.
Each prediction records the two dates, edit, eligible SEC accessions, answer key,
three decisions and scores when inference ran. A simulated passage has no SEC accession.
The input hash covers the JSON-encoded pair of premise and claim.

After [setting up the project](../../CONTRIBUTING.md#python-environment), check the
published results without installing model packages. The test rebuilds the questions,
replays the saved scores and checks the rules, input hashes and website figures.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_local_nli.py
```

To run the model yourself, download the pinned files once if they are missing.
The weights alone are about 568 MB. Run from the repository root.

```sh
uv run --no-sync --with huggingface-hub==0.36.2 python - <<'PY'
from huggingface_hub import snapshot_download
from fdre.evals.local_nli import MODEL, REVISION
snapshot_download(MODEL, revision=REVISION,
                  allow_patterns=["*.json", "spm.model", "model.safetensors"])
PY
```

The benchmark reads only the local snapshot. The temporary Python packages below
stay outside the application dependencies. Choose a new output path for each run.

```sh
HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false uv run --no-sync \
  --with torch==2.9.1 --with transformers==4.57.6 \
  python -m scripts.benchmarks.local_nli \
  --input data/evals/results/temporal-nli-v1 --output /tmp/fdre-nli-rerun.jsonl
```

The first run took about 10 seconds on an Apple silicon Mac with cached packages
and weights, including startup and 296 model calls. A second local run reproduced
the predictions byte for byte. Scores can differ slightly across machines.
The website reads a [small static summary](../../apps/web/app/lab/comparison.json).
The API, scheduled jobs and test suite never load this model.
