# What did the filing actually date?

**The new check stopped all six earlier false confirmations. On new
examples it stopped five of eight and kept all 25 recognized purchases.**
We kept this check in the research reader. The [Lab](https://thefdre.com/lab#acquisition-scope)
shows the results from the first run.

## Results on new examples

The two readers saw the same 32 fictional pairs. Each pair contains one
sentence that supports a purchase and a similar sentence that does not.
For example, buying a film library does not establish ownership of the
studio. We tested coverage on a separate set of 32 real buyers.

| Measure | Dated transfers | With purchase check |
| --- | ---: | ---: |
| False confirmations | 8/32 | 3/32 |
| Supported purchases recognized | 25/32 | 25/32 |
| Both sentences handled correctly | 17/32 | 22/32 |
| Real buyers with both dates correct | 22/32 | 22/32 |
| Answerable filing questions answered | 148/192 | 148/192 |
| Wrong filing answers | 0/148 | 0/148 |
| Answers before disclosure | 0/64 | 0/64 |
| Reversals after moving the closing earlier | 0/22 | 0/22 |
| Original and edited question both correct | 218/320 | 218/320 |
| Correct across all filing trials | 404/448 | 404/448 |

Five false confirmations went away and none appeared. With only five
pairs where the decisions differed, the exact paired test gives p = 0.0625.
That falls short of the evidence we required for a firm conclusion.
We still kept the change because it passed every coverage and timing
check in the protocol below. Both readers missed seven supported purchases.

### The three remaining errors

The [sentences](../../data/evals/results/temporal-hybrid-v9/pairs.json)
and [predictions](../../data/evals/results/temporal-hybrid-v9/pair_results.json)
show why a consistent date comparison can still give the wrong answer.

- Dovelith bought all the fiber routes that Bramblequay owned. The
  percentage described the routes. The reader credited Dovelith with
  buying Bramblequay.
- Linmere obtained a right of first refusal on all shares of Ruskford.
  The passage never said the shares changed hands.
- Harthmere finished paying for Valebrook. The date established when
  payment ended and left the closing date open.

Every confirmation, including these three, changed from yes to no at the
previous day's deadline and back to yes when the event moved earlier.
Both readers withheld every answer before disclosure. We left the first
run unchanged and did not revise the check on these examples.

### Coverage on filings

All [448 decisions, dates and citations](../../data/evals/results/temporal-hybrid-v9/first_run.jsonl)
matched (paired p = 1). Both readers left ten original deals unanswered.
The sample shows no observed loss of coverage. It cannot tell us how
often the false confirmations occur in filings.

### Earlier examples used for development

The [earlier pairs](../../data/evals/results/temporal-hybrid-v9/development_results.json)
went from five to ten pairs correct out of 32. Both readers recognized ten
supported purchases. One of the six corrected negatives had a positive
counterpart that both readers missed. The earlier sets from v3 through v8
lost no supported purchases. All 4,480 filing trials across 320 earlier
buyers gave identical decisions, including the asset acquisition the
[ownership experiment](acquisition_ownership.md) dropped.

## Protocol fixed before scoring

Compare the current [dated transfer reader](acquisition_transfers.md) with
a check on the object and timing of the purchase. Both use the same
sentence with its date hidden and the same local model,
`cross-encoder/nli-deberta-v3-small` at
`fa2804872c3b4bd748f38c0185cc85775361e735`. Run on one CPU thread and
reuse identical model inputs. Code still checks availability, rejects a
closing after disclosure and compares dates. Keep the earlier
[ownership experiment](acquisition_ownership.md) separate.

The new check can withhold an answer. It cannot confirm a purchase on
its own. For example, buying a company's notes does not mean buying the
company. A later installment can have its own date. Read the object in
active and passive sentences and in phrases like “the acquisition of.”
Distinguish buying an option from exercising one and closing the purchase.

The filing labels include asset deals. They measure whether the reported
transaction closed, even for purchases of a business through its assets
or a completed acquisition of product rights. A positive result on this
set cannot establish full legal ownership of the company. Leave every
earlier label unchanged.

### What counts as improvement

1. **Development checks.** Stop the six false confirmations on the
   [earlier pairs](../../data/evals/results/temporal-hybrid-v7/pairs.json)
   and preserve all supported purchases the reader recognized. Check all
   320 earlier buyers and the published fictional pairs for regressions.
2. **Primary test.** Count false confirmations on the unsupported side of
   32 new fictional pairs. A pair passes only if the supported side yields
   yes and the other side yields insufficient evidence. Report correct
   positives and both sides together so withholding every answer cannot
   improve the result. Run a two-sided exact McNemar test on the changes
   in false confirmations, counting each pair once.
3. **Timing.** Repeat each side with the previous day's deadline, then move
   the event one day earlier at that deadline. Every recognized purchase
   must give yes, no, yes. Check for no answer a second before disclosure.
   The original deadline is October 13, 2023 and the cutoff is midnight
   UTC on October 24. A consistent sequence alone cannot validate which
   event the date describes.
4. **Filing coverage.** Use the [same 14 trials per new buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
   on 32 buyers. The original answers must be no for the day before
   closing and yes for closing day when the filing becomes available.
   Compare buyers with both answers correct using the same paired test.
   Report errors and coverage over 448 trials, including edits that remove,
   reword or move the closing, turn it into a plan or replace the deal
   with a partnership. Check dates and citations on answered questions.

Adopt the candidate only if false confirmations fall on new pairs with
no new false confirmations, no loss of any recognized positive or passed
pair, and no loss of a correct filing answer. Require no increase in wrong
filing answers, no early answers and no reversals after moving the closing
earlier. Require the development and timing checks above. Use p < 0.05
for a statistically conclusive difference. Publish the first run either way.

### Frozen inputs

An independent collector checked names, issuer aliases, both parties,
identifiers, deals and 441 accessions against the ten prior groups. The
collector used retained documents and focused SEC searches. Each excerpt
is at most 25 consecutive words verified against its primary document,
form, issuer and acceptance time. Each closing names a target and gives
one written date. The selection favors clear disclosures and includes
31 quarterly reports and one annual report. This measures decisions
on selected passages. It does not measure search quality.

The collector reviewed up to three earlier 10-K or 10-Q filings within
430 days before each closing, preferring dated agreements. Of 70 reports
reviewed, 17 supplied an earlier excerpt. Missing evidence means none was
selected. An independent writer prepared eight fictional pairs each on
assets, rights, payment dates and other changes in meaning, without seeing
the code, earlier pairs or predictions. The names are new to the benchmark.

All three files stayed outside the repository until the scoring code
and protocol were committed under the [holdout policy](holdout_policy.md).
Unseen refers to the implementation team. We cannot rule out model
exposure during training.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `21c4bd9c1e64253831c8d35423f807b95b369624fe1480db4fb7caea1e779da5` |
| temporal_pending.json | `98cf942c7d539dc07b6f93f4a4f28f435c7821269a789532ce637f02d1442471` |
| pairs.json | `d45e483ce048e29cc7a44f24b68e88e8fdce5c3db92781f946c9c1af09d404af` |

## Reproduce the results

The [frozen code](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/5d86a6d3a1103e01e0eb28c14c171ea0208c0832)
and [manifest](../../data/evals/results/temporal-hybrid-v9/manifest.json)
identify the first run. Replay the saved scores without installing a model.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_temporal_entailment.py tests/unit/fdre/test_local_nli.py
```

To repeat inference, follow the [local model setup](local_nli.md#reproduce-the-results)
first. Run these commands from the repository root.

```sh
work=$(mktemp -d)
sample=data/evals/results/temporal-hybrid-v9
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
run_scope_study() {
  uv run --no-sync --with torch==2.9.1 --with transformers==4.57.6 python "$@"
}
run_scope_study -m scripts.benchmarks.local_nli --purchase-scope \
  --input "$sample" --output "$work/first_run.jsonl" > "$work/scope.json"
cmp "$work/first_run.jsonl" "$sample/first_run.jsonl"
cmp "$work/scope.json" apps/web/app/lab/scope.json
run_scope_study - "$sample" <<'PYTHON'
import json
import sys
from pathlib import Path
from fdre.evals.local_nli import contrast_predictions, local_predictor

sample = Path(sys.argv[1])
predict = local_predictor()
for name, source in [
    ("pair_results", sample),
    ("development_results", sample.parent / "temporal-hybrid-v7"),
]:
    rows = contrast_predictions(source / "pairs.json", predict, scope=True)
    assert (json.dumps(rows, indent=2) + "\n").encode() == (sample / f"{name}.json").read_bytes()
    positives, negatives = rows[::2], rows[1::2]
    for method in ("transfer", "scope"):
        print(name, method, "recognized", sum(r[method] == "yes" for r in positives),
              "false confirmations", sum(r[method] == "yes" for r in negatives))
PYTHON
```

With the local model cached, the filing comparison took 3.94 seconds on
an Apple silicon Mac. The readers shared 54 distinct model inputs.
The Lab displays saved results. This adds no paid requests, hosted
services or model dependencies to live search or continuous integration.
