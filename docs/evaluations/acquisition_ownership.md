# What did the buyer acquire?

**We kept the [first change](acquisition_transfers.md) in the research reader.**
It recovered 14 of 21 missed purchases. On unseen examples it passed one more
fictional pair and preserved every filing answer. The stricter ownership
check below lost a deal the original reader recognized. It remains available
for experiments only. [See the comparison in the Lab](https://thefdre.com/lab#acquisition-transfers).

## Second results

Both studies compare against the reader that checks who received payment.
After the first study we used its examples for development. The ownership
check then recognized five more of those 32 deals and eliminated all six
false confirmations on those fictional pairs. We froze the new rules before
opening the second sample.

| Second sample | Previous hybrid | Ownership check |
| --- | ---: | ---: |
| New fictional pairs passed | 4/32 | 4/32 |
| New purchases recognized | 4/32 | 4/32 |
| False confirmations on new pairs | 0/32 | 0/32 |
| Both dates correct on new filings | 25/32 | 25/32 |
| Answerable filing questions answered | 162/192 | 162/192 |
| Wrong filing answers | 0/162 | 0/162 |
| Answers before disclosure | 0/64 | 0/64 |
| Reversals after moving the closing earlier | 0/25 | 0/25 |
| Original and edited question both correct | 250/320 | 250/320 |
| Correct across all filing trials | 418/448 | 418/448 |

The tie hides two changes (paired p = 1).

- [Real Brands](https://www.sec.gov/Archives/edgar/data/1084133/000126493124000027/real10q124.htm)
  said it purchased DePetrillo Real Estate Holdings. The new reader recognized
  the purchase and answered four more questions correctly.
- [iAnthus](https://www.sec.gov/Archives/edgar/data/1643154/000095017024038196/ithuf-20231231.htm)
  acquired substantially all the assets and liabilities of CBD For Life
  through a subsidiary. The benchmark counts the deal. Requiring ownership of
  the company left four previously correct questions unanswered. That loss
  broke the coverage rule we set before scoring.

Both readers missed 28 of 32 purchases in the [new fictional pairs](../../data/evals/results/temporal-hybrid-v8/pair_results.json).
The date checks passed for all four recognized purchases. Neither study
establishes a reliable improvement on unseen filings.

### Follow-up after scoring

We also replayed the **first** change on the second sample using the saved
model scores. It got both dates right for 26 buyers against 25 for the
previous hybrid. It picked up Real Brands and kept iAnthus. It answered
166 of 192 supported questions with no errors, early answers or reversals.
It passed the same four fictional pairs. We chose this comparison after
seeing the results, so it carries less weight than the two planned tests.

The [frozen revision](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/ed60083da91583b610abe724a8587e7a6effebfb)
records the second protocol and code. The [manifest](../../data/evals/results/temporal-hybrid-v8/manifest.json)
identifies the model, runtime and inputs. The [filing results](../../data/evals/results/temporal-hybrid-v8/first_run.jsonl)
include each decision, date, citation and model score.

## Second protocol fixed before scoring

The [first comparison](acquisition_transfers.md) passed the adoption rule
by one fictional pair and made no gains on the filings. It also exposed
errors that the two readers shared. We used those results to design a
second test on different companies. We keep the original
[payment-aware hybrid](acquisition_payments.md) as the baseline in both
comparisons. We never pool the two samples.

### What changes

The revised reader still checks for a dated transfer between the named
parties. When matching the sentence structure it treats a complete
purchase of equity as a purchase of the business. It recognizes common
legal suffixes, short quoted names and prices. The model still reads the
whole passage with the date hidden.

The reader checks the object of the purchase before consulting the model.
Buying all of a company's bonds or paying for an option does not establish
ownership of the business. If the only date follows a separate installment
payment, the reader withholds the closing date. When the date directly
follows the purchase, a later payment need not disqualify it.

Use the [same local model, date checks and measures](acquisition_transfers.md#protocol-fixed-before-scoring)
as in the first run. Pin `cross-encoder/nli-deberta-v3-small` at
`fa2804872c3b4bd748f38c0185cc85775361e735` on one CPU thread. Reuse scores
for identical model inputs.

### Decision

Measure each new buyer once. The primary filing outcome requires a
correct no for the day before the close and a correct yes for closing
day at filing acceptance. Use the two-sided exact McNemar test. A p-value
below 0.05 is required to call the filing difference conclusive.

Separately count new fictional pairs where the reader confirms only the
supported purchase. Include eight active, eight passive or seller-led,
eight payment and eight timing or scope pairs. Use the same October 13,
2023 deadline and October 24 midnight UTC cutoff. Repeat the previous-day,
earlier-closing and pre-disclosure checks on both sides. Score the two
previous fictional sets separately as development results.

Require more new filing wins than losses or more new fictional pairs
passed, with no decline on either measure. Preserve every correctly
answered filing question and every recognized positive in the new pairs.
Require no new false confirmations, no increase in wrong filing answers,
no early answers and no reversals after moving a closing earlier. A
recognized purchase must still yield yes on closing day, no for the day
before and yes after moving the closing back to that day. Publish all
results and report any weaknesses, including inconclusive gains.

### Second set of frozen inputs

Independent collectors screened buyer and target names, stored aliases,
company identifiers, deals and filing accessions against nine earlier sets
(288 buyers). They used the previous search strategy and verified each
contiguous excerpt against the primary SEC document, including the form,
issuer and filing acceptance time. Each closing passage includes the
target and one written closing date. The selection favors explicit
disclosures. The benchmark measures answers on selected evidence, not the
ability to find that evidence through search.

Collectors checked up to three earlier 10-K or 10-Q filings within 430 days
before each closing, preferring dated agreements. They selected ten
earlier disclosures. Each excerpt has at most 25 words. A separate writer
prepared 32 fictional pairs without consulting implementation or results.
The [holdout policy](holdout_policy.md) applies. All three files stayed
private until the scoring code and protocol were committed. New means
unseen by the implementation team. We cannot establish which names the
model saw during training.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `4188fb1723454ba1b3fb4cad2e029b8418778b0f92c5b9b81d09c2dd4dd9dd5f` |
| temporal_pending.json | `9d59c4c29401199b6af9ab199859c5f51b4931b36a6d174a9d3ab8378b9bef72` |
| pairs.json | `3837707ffe4e0c4f9093595818b5db2a5f6255a16eb5d91aadb20b3f630dd079` |

## Reproduce the results

The [first study](acquisition_transfers.md) uses `--transfer` on v7.
The second uses `--ownership` on v8. Both use the same cached model.

Replay the saved scores, including the follow-up on the second sample,
without installing the model.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_temporal_entailment.py tests/unit/fdre/test_local_nli.py
```

To repeat inference, follow the [local model setup](local_nli.md#reproduce-the-results)
first. Run these commands from the repository root.

```sh
work=$(mktemp -d)
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
run_event_study() {
  uv run --no-sync --with torch==2.9.1 --with transformers==4.57.6 python "$@"
}
check_filings() {
  sample=data/evals/results/temporal-hybrid-$1
  run_event_study -m scripts.benchmarks.local_nli --"$2" \
    --input "$sample" --output "$work/$1.jsonl" > "$work/$2.json"
  cmp "$work/$1.jsonl" "$sample/first_run.jsonl"
  cmp "$work/$2.json" "apps/web/app/lab/$2.json"
}
check_filings v7 transfer
check_filings v8 ownership
run_event_study - <<'PYTHON'
import json
from fdre.evals.local_nli import DATA, contrast_predictions, local_predictor

predict = local_predictor()
for version in ("v7", "v8"):
    study = DATA / "results" / f"temporal-hybrid-{version}"
    cases = {"pair_results": version, "development_results": "v6"}
    if version == "v8":
        cases["previous_pairs"] = "v7"
    for name, source in cases.items():
        path = study.parent / f"temporal-hybrid-{source}" / "pairs.json"
        rows = contrast_predictions(path, predict, transfer=version == "v7", ownership=version == "v8")
        assert (json.dumps(rows, indent=2) + "\n").encode() == (study / f"{name}.json").read_bytes()
PYTHON
```

On an Apple silicon Mac with the model cached, the filing runs took 5.50
and 5.67 seconds. The two readers shared 53 distinct model inputs in the
first run and 58 in the second. Offline reruns reproduced the files byte
for byte on that machine. The Lab displays saved results. Live search
and continuous integration need no new models, services or paid requests.
