# Who bought the company and who got paid?

[Open the lab](https://thefdre.com/lab#acquisition-payments) ·
[Inspect the first run](../../data/evals/results/temporal-hybrid-v6/first_run.jsonl) ·
[Reproduce the results](#reproduce-the-results)

**We kept the payment check in the research reader.** In sentences that
swapped the buyer and the payment recipient, it stopped all 27 false
confirmations and kept every correct purchase. It also fixed the original
[Belmorren Rail error](acquisition_direction.md#what-changed-when-we-switched-the-parties).

The improvement comes from synthetic examples. None of the 32 new
closing passages or ten earlier disclosures named a payment recipient.
Those filings let us check whether the change cost us any coverage.
Every decision, date and citation stayed the same.

## Swapping the names

For each company we asked whether it bought the target. A pair passes when
the reader answers yes in the purchase case and withholds in the other.
Withholding twice fails the pair.

| Measure | Previous hybrid | With payment check |
| --- | ---: | ---: |
| Name swaps passed | 4/32 | 31/32 |
| Correct purchases recognized | 31/32 | 31/32 |
| Recipients mistaken for buyers | 27/32 | 0/32 |
| Varied pairs passed | 2/24 | 3/24 |
| Correct purchases recognized | 3/24 | 3/24 |
| Recipients mistaken for buyers | 1/24 | 0/24 |

The [name swaps](../../data/evals/results/temporal-hybrid-v6/control_results.json)
use a single sentence structure. Both readers missed the purchase of
Elite Health Plan. An existing rule reads “Plan” in the name as a sign
the purchase has yet to happen.

The [independently written pairs](../../data/evals/results/temporal-hybrid-v6/pairs.json)
were harder. One active pair changed. When Ouskerran Group bought
Evrindell Cargo, Talnoric Freight received the purchase price. The
previous reader credited Talnoric Freight with the purchase. The new
reader withheld and still recognized the deal when the names traded
places. Both readers passed two mixed pairs involving refunds to buyers.
Neither passed any of the eight passive pairs.

The [recorded scores](../../data/evals/results/temporal-hybrid-v6/pair_results.json)
show that existing rules rejected the other 21 purchases before the model
ran. For example, “purchased” alone does not pass the existing check for
completion. A date in the middle of a sentence can also fall outside the
accepted patterns. The payment check leaves those restrictions in place.

## Results on new filings

| Measure | Previous hybrid | With payment check |
| --- | ---: | ---: |
| Buyers with both dates correct at filing | 27/32 | 27/32 |
| Answerable questions answered | 170/192 | 170/192 |
| Wrong yes or no answers | 0/170 | 0/170 |
| Answers before disclosure | 0/64 | 0/64 |
| Yes changed to no after an earlier close | 0/27 | 0/27 |
| Correct yes after moving the close earlier | 27/32 | 27/32 |
| Original and edited questions both correct | 270/320 | 270/320 |
| Correct across all trials | 426/448 | 426/448 |

The readers tied on every buyer (p = 1). Both withheld all 256 answers
with insufficient evidence. The 22 unanswered questions with enough
evidence came from five deals. Each miss affected two deadlines for
both the original and the earlier close. One affected the rewrite too.

- [OrthoPediatrics](https://www.sec.gov/Archives/edgar/data/1425450/000142545024000033/kids-20240331.htm)
  used “purchased” for the acquisition of Boston Brace International.
- [VNUE](https://www.sec.gov/Archives/edgar/data/1376804/000182912624004192/vnueinc_10q.htm)
  followed the closing with a second sentence. The reader requires a single
  sentence for this kind of acquisition.
- [Cambridge Bancorp](https://www.sec.gov/Archives/edgar/data/711772/000095017024029896/catc-20231231.htm)
  placed the merger heading directly before the date. The reader missed the
  boundary between the heading and the closing statement.
- [U.S. NeuroSurgical Holdings](https://www.sec.gov/Archives/edgar/data/1089815/000114036124026235/ef20026325_10q.htm)
  acquired Elite Health Plan through a subsidiary. The name triggered the
  same “Plan” rule on the filing and its rewrite.
- [Knowles](https://www.sec.gov/Archives/edgar/data/1587523/000158752324000017/kn-20231231.htm)
  described a purchase of all outstanding common shares of Integrated
  Microwave Corporation. The model ranked neutral above confirmation.

During development the new check preserved all 3,136 decisions on 224
earlier buyers. On the 24 previous fictional pairs it corrected the
one remaining false confirmation and kept all eight recognized purchases.
The new examples are now public regression cases. The website displays
saved results. Live search and research answers are unchanged.

## Protocol fixed before scoring

“Summit received payment when Delta bought Orbit” gives us evidence that
Delta bought Orbit. It leaves a question about Summit buying Orbit
unanswered. The [previous reader](acquisition_direction.md) confused
those roles even after it learned to check the seller named after “from.”

Compare that reader with the same hybrid plus a payment check. When the
proposed buyer appears as a recipient, look for a separate link between
that company, the purchase and the target. A buyer can receive cash too,
for example a refund. Withhold on a receipt alone. A date on a later
payment cannot establish the closing day.

Both readers check the filing cutoff and require one valid written date
no later than disclosure. They replace it with “that date” before asking
the same local model whether the named buyer acquired the target. Code
compares dates and withholds an answer when eligible passages disagree.
Use `cross-encoder/nli-deberta-v3-small` at revision
`fa2804872c3b4bd748f38c0185cc85775361e735` on one CPU thread, with shared
scores for identical inputs. The new rule can exclude evidence. It cannot
confirm a deal.

### Measures and decision

1. **Swapped names.** For each new issuer A and target T, take B from
   the next record, wrapping around at the end. Write “B received payment
   in full when A bought T on October 13, 2023.” Swap A and B in the
   second sentence. Ask about A both times. The primary measure counts
   pairs where the reader confirms the first purchase and withholds on
   the second. Count false confirmations and correct positives separately.
   This tests one sentence structure with 32 sets of names.
2. **Varied wording.** Use the same scoring rule on 24 independent
   fictional pairs. Eight use active wording, eight use passive wording
   and eight vary the relationship between a payment and a purchase.
   In both sets of synthetic pairs use October 13, 2023 as the deadline
   and October 24 at midnight UTC as the evidence cutoff. Neither set
   represents claims from filings.
3. **Filing coverage and dates.** Run the [same 14 trials per buyer](hybrid_nli.md#protocol-fixed-before-the-first-run)
   on the SEC sample. Ask about the day before closing and closing day,
   just before and at acceptance. Also test removing the closing passage,
   replacing it with a plan or partnership, rewording the deal and moving
   the close one day earlier. Compare both original answers correct at
   filing with a two-sided exact McNemar test, counting each buyer once.
   Report answerable questions answered, wrong answers, early answers,
   date reversals and accuracy on original/edit pairs. Trials share
   evidence. The 448 answers are not independent observations.

Keep the check in the research reader only if it corrects the original
mistake, passes more swapped pairs and reduces false confirmations there.
Require no new false confirmations or lost positive answers in either
set of pairs. Preserve all correct yes or no answers on filing trials.
Allow no increase in wrong answers, no answers before disclosure and no
yes changing to no when the close moves earlier. Publish all results
even if a condition fails. A tie on the filings cannot establish an
improvement in filing accuracy.

### Frozen inputs

Independent collectors checked the 32 new buyers, targets, aliases,
company identifiers, deals and accessions against all seven previous
groups (224 buyers). They verified the excerpts, issuer, form, filing
links and acceptance times against SEC records. Each closing excerpt
names the target and has one written closing date. The sample favors
clear disclosures that name a buyer or state the price.

Collectors reviewed up to three earlier 10-K or 10-Q filings per buyer
within 430 days before closing, preferring dated agreements. Ten earlier
passages qualified. A missing passage means no earlier evidence was
selected. All excerpts have at most 25 consecutive words.

A separate writer prepared the fictional pairs. The inputs stayed outside
the repository until the scoring code and protocol were committed, under
the [holdout policy](holdout_policy.md). Selection used no model outputs.
Unseen means new to this evaluation. Model training exposure is unknown.

| File | SHA-256 |
| --- | --- |
| temporal_acquisitions.json | `42a2ae15d291614a3d4e63d0ca6ead5d0b7f6aa886734d2def3e9c414ef9047f` |
| temporal_pending.json | `0a870ae877d1bcb939ce9d4ca79bc0ab7635c2f40bfe956b5b2035004d39d212` |
| pairs.json | `0faa5a80d043daa64bc753c8652eb626ddcab4481c7d5adb54327daf0c0cb930` |

## Reproduce the results

The [frozen revision](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/a37fa4e9ff25981811459ff24cf2e5821e145ec7)
records the scoring code and protocol before the first run. The
[manifest](../../data/evals/results/temporal-hybrid-v6/manifest.json)
records the model, package versions and file hashes. Replay the saved
scores without installing the model.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_temporal_entailment.py tests/unit/fdre/test_local_nli.py
```

To repeat inference, follow the [local model setup](local_nli.md#reproduce-the-results)
first. Run these commands from the repository root.

```sh
work=$(mktemp -d)
sample=data/evals/results/temporal-hybrid-v6
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
run_payment_study() {
  uv run --no-sync --with torch==2.9.1 --with transformers==4.57.6 python "$@"
}
run_payment_study -m scripts.benchmarks.local_nli --payment \
  --input "$sample" --output "$work/first_run.jsonl" > "$work/payment.json"
run_payment_study - "$sample" "$work" <<'PY'
import json
import sys
from pathlib import Path
from fdre.evals.local_nli import contrast_predictions, payment_controls, local_predictor

sample, work = map(Path, sys.argv[1:])
predict = local_predictor()
controls = payment_controls(sample, predict)
pairs = contrast_predictions(sample / "pairs.json", predict, payment=True)
for name, results in [("control_results.json", controls), ("pair_results.json", pairs)]:
    (work / name).write_text(json.dumps(results, indent=2) + "\n")
PY
for file in first_run.jsonl control_results.json pair_results.json; do
  cmp "$work/$file" "$sample/$file"
done
cmp "$work/payment.json" apps/web/app/lab/payment.json
```

The filing run took 3.7 seconds on an Apple silicon Mac with the model
cached. Both readers shared 59 distinct model inputs. A second offline
run reproduced every file above byte for byte on that machine. The lab
displays [saved results](../../apps/web/app/lab/payment.json). The
check adds no hosted service, paid requests or model dependencies to CI.
