# Was the company the target of the purchase?

**The new check stopped all three earlier false confirmations. On 48
new pairs it stopped four of six and kept every purchase the previous
reader recognized.** We kept the change in the research reader.
[See the results in the Lab](https://thefdre.com/lab#acquisition-transactions).

## Results on new examples

Each fictional pair contains a supported purchase and a similar sentence
that leaves the purchase or its closing date uncertain. We tested
coverage separately on filings from 32 new buyers.

| Measure | Previous hybrid | Revised hybrid |
| --- | ---: | ---: |
| False confirmations | 6/48 | 2/48 |
| Supported purchases recognized | 35/48 | 35/48 |
| Both sentences handled correctly | 30/48 | 34/48 |
| Real buyers with both dates correct | 30/32 | 30/32 |
| Answerable filing questions answered | 184/192 | 184/192 |
| Wrong filing answers | 0/184 | 0/184 |
| Answers before disclosure | 0/64 | 0/64 |
| Reversals after moving the closing earlier | 0/30 | 0/30 |
| Original and edited question both correct | 300/320 | 300/320 |
| Correct across all filing trials | 440/448 | 440/448 |

Four false confirmations went away and none appeared. With just four
disagreements, the two-sided paired test gives p = 0.125. The result
meets the coverage and timing requirements below. We need more evidence
to conclude the change reliably reduces errors. Both readers missed
13 supported purchases.

### What changed

Three corrections involved a buyer purchasing property from the company
in question. For example, Alverbrook bought a canning line from Fenmere.
That makes Fenmere the seller. The fourth correction involved the right
to match a bid. Holding that right leaves the purchase undecided.

Two errors remain in the [fictional examples](../../data/evals/results/temporal-hybrid-v10/pairs.json).

- Clayford bought a sawmill that belonged to Pennhollow. Both readers
  treated Pennhollow as the target.
- Linenstone acquired Brookquill a month before paying the balance.
  Both readers used the payment date for the earlier acquisition.

Every confirmation, including those two, gave the expected sequence
when the deadline and the date moved. The [saved answers](../../data/evals/results/temporal-hybrid-v10/pair_results.json)
show why consistent date arithmetic alone cannot guarantee the right
event. Neither reader answered before disclosure. We preserved these
results without adjusting the rules after scoring.

### Filing coverage

All [448 filing decisions, dates and citations](../../data/evals/results/temporal-hybrid-v10/first_run.jsonl)
matched (paired p = 1). Both readers withheld answers on two original
deals. [DHI Group](https://www.sec.gov/Archives/edgar/data/1393883/000139388325000106/dhx-20250630.htm)
reported buying substantially all of Agile Onboarding's assets and
assuming substantially all its liabilities. [Insteel Industries](https://www.sec.gov/Archives/edgar/data/764401/000143774925022906/iiin20250628_10q.htm)
described an asset purchase that excluded cash and accounts receivable.

### Earlier examples used for development

On the [previous 32 pairs](../../data/evals/results/temporal-hybrid-v10/development_results.json)
the reader stopped confusing property ownership, a right of first refusal
and a payment with company purchases. Correct pairs rose from 22 to 25.
The same 25 purchases were recognized. All 4,928 earlier filing trials
across 352 buyers returned identical decisions. The earlier fictional sets
lost no supported purchases.

## Protocol fixed before scoring

Compare the [purchase scope reader](acquisition_scope.md) at
`9c8dfb14628aac52e36d8004d5b83902764fb530` with a check for related
transactions. For example, a company can own the property being sold.
A right to make an offer can cover all the shares. A payment for a
purchase can have a different date from the closing. In each case the
new check looks for the link between the completed action and its object.
It can withhold an answer. It cannot certify a closing by itself.

The check uses the existing company markers. It keeps the model input,
classifier and date comparison unchanged. Use the same local model
`cross-encoder/nli-deberta-v3-small`, revision
`fa2804872c3b4bd748f38c0185cc85775361e735`, on one CPU thread.
Hide the date in the passage, reuse identical inputs, check disclosure
time and compare the closing date with the inclusive deadline in code.

### Decision

- **Development.** Fix the three false confirmations on the
  [previous pairs](../../data/evals/results/temporal-hybrid-v9/pairs.json).
  Keep every supported purchase recognized on earlier pairs and every
  correct answer on the 352 earlier buyers.
- **Primary test.** Count false confirmations on the unsupported side of
  48 new fictional pairs, one observation per pair. Report how many
  supported purchases each reader recognized. Passing a pair requires
  yes on the supported side and insufficient evidence on the other.
  Use a two-sided exact McNemar test on changes in false confirmations.
- **Time checks.** Follow the [previous protocol](acquisition_scope.md#what-counts-as-improvement).
  Ask both sides about October 13, 2023 at the October 24 midnight UTC
  cutoff. Ask about the previous day, then move the event back one day
  at that deadline. Every recognized event must give yes, no, yes.
  Require no answer one second before the evidence is available.
- **Coverage.** Use the [14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
  on 32 new buyers. Check no for the day before the closing and yes on
  closing day at filing acceptance. Compare buyers with both answers
  right using the same paired test. Report coverage, errors, dates and
  citations across all 448 trials. These include removal, paraphrase,
  plan, partnership and earlier-closing edits.

Keep the change only if new false confirmations fall without adding any,
losing a recognized purchase, losing a passed pair or losing a correct
filing answer. Require no increase in wrong filing answers, no early
answers, no yes-to-no reversals after an earlier close and all development
and time checks above. Report a difference as conclusive only for
p < 0.05. Publish the first run regardless of the outcome.

### Inputs reserved for the comparison

An independent collector screened both parties, aliases, identifiers,
deals and 490 previous accessions against all 11 earlier groups. Each
excerpt contains at most 25 consecutive words verified against the
primary SEC document, issuer, form and acceptance time. The closing
sample has 21 quarterly and 11 annual reports. The collector reviewed
81 earlier reports, up to three per buyer in the 430 days before closing,
preferring dated agreements. Sixteen earlier passages were selected.
Missing earlier evidence means none was selected.

The filings favor explicit disclosures and include asset purchases.
They test whether a reported deal closed on evidence already selected.
They cannot tell us how often a search would find the right evidence or
how often the errors occur in real filings.

An independent writer prepared 12 pairs each on property ownership,
acquisition rights, payment dates and other changes in meaning. The
writer checked invented names against the repository without seeing
prior examples, scoring code or outputs.

The [holdout policy](holdout_policy.md) applies. These inputs stayed
private until the scoring code and protocol were committed. Unseen
means new to the implementation team. We cannot establish which
companies the model saw in training.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `6771b9a7768399ba5072a0ce82f2c4ce062f6e8b3c9b7fa51f85b173efd2bac4` |
| temporal_pending.json | `e587b195d818044d1132d631704a0f260042cc3ae530f2880da567ddc995d043` |
| pairs.json | `248c91d2c7834f71289c3cbb5237dfbb39243277311cd0d62e07461a2156f85c` |

## Reproduce the results

The [frozen code](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/c6d91d5e7d4867606f30fa2821171f12ffb6531b)
and [manifest](../../data/evals/results/temporal-hybrid-v10/manifest.json)
identify the first run. The tests replay both studies from saved scores
without installing the model.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_temporal_entailment.py tests/unit/fdre/test_local_nli.py
```

To repeat inference, follow the [local model setup](local_nli.md#reproduce-the-results)
first. Run these commands from the repository root.

```sh
work=$(mktemp -d)
sample=data/evals/results/temporal-hybrid-v10
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
run_transaction_study() {
  uv run --no-sync --with torch==2.9.1 --with transformers==4.57.6 python "$@"
}
run_transaction_study -m scripts.benchmarks.local_nli --transaction \
  --input "$sample" --output "$work/first_run.jsonl" > "$work/transaction.json"
cmp "$work/first_run.jsonl" "$sample/first_run.jsonl"
cmp "$work/transaction.json" apps/web/app/lab/transaction.json
run_transaction_study - "$sample" <<'PYTHON'
import json
import sys
from pathlib import Path
from fdre.evals.local_nli import contrast_predictions, local_predictor

sample = Path(sys.argv[1])
predict = local_predictor()
for name, source in [
    ("pair_results", sample),
    ("development_results", sample.parent / "temporal-hybrid-v9"),
]:
    rows = contrast_predictions(source / "pairs.json", predict, transaction=True)
    assert (json.dumps(rows, indent=2) + "\n").encode() == (sample / f"{name}.json").read_bytes()
    positives, negatives = rows[::2], rows[1::2]
    for method in ("scope", "transaction"):
        print(name, method, "recognized", sum(r[method] == "yes" for r in positives),
              "false confirmations", sum(r[method] == "yes" for r in negatives))
PYTHON
```

The filing run took 5.99 seconds on an Apple silicon Mac with the
model cached. The two readers shared 62 distinct model inputs. The
Lab displays saved results. This change adds no paid calls, services
or model dependencies to live search or continuous integration.
