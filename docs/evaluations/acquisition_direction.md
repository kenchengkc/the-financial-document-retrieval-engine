# Did the filing name the buyer or the seller?

[Open the lab](https://thefdre.com/lab#acquisition-direction) ·
[Inspect the first run](../../data/evals/results/temporal-hybrid-v5/first_run.jsonl) ·
[Reproduce the results](#reproduce-the-results)

**We kept the seller check in the research reader.** The original hybrid
accepted “acquired by” and “acquired from” as proof of the same purchase
for all 32 new company names. The check stopped all 32 false confirmations
and kept all 32 correct ones. These sentences were written for the test.
On the actual filings and their edits, the check left every answer, date
and citation unchanged.

## What changed when we switched the parties?

A pair passes when the reader confirms the purchase and withholds an
answer on the other sentence. Withholding both fails the pair.

| Measure | Original hybrid | With seller check |
| --- | ---: | ---: |
| One-word pairs passed | 0/32 | 32/32 |
| Purchases recognized in those pairs | 32/32 | 32/32 |
| Sellers mistaken for buyers | 32/32 | 0/32 |
| Independently written pairs passed | 2/24 | 7/24 |
| Purchases recognized in those pairs | 8/24 | 8/24 |
| False confirmations in those pairs | 6/24 | 1/24 |

The [one-word pairs](../../data/evals/results/temporal-hybrid-v5/control_results.json)
reuse one sentence structure. They isolate the effect of a preposition.
The [fictional examples](../../data/evals/results/temporal-hybrid-v5/pairs.json)
test a wider range of phrasing. The [saved decisions](../../data/evals/results/temporal-hybrid-v5/pair_results.json)
show gains from 0 to 3 of 8 passive pairs, 1 to 2 of 8 active pairs and
1 to 2 of 8 mixed pairs. The preregistration described the mixed group
too narrowly. The writer also used phrases such as “former owner” and
“purchaser.” We scored all 24 pairs as supplied.

Both versions missed 16 of the 24 purchases. Existing checks blocked all
16 before the model ran. For example, “was sold to” can identify the buyer,
but the reader rejects sales language. The remaining false confirmation
was “Belmorren Rail received payment in full when Carvellan Forge bought
Tarnoss Axles on October 13, 2023.” The reader credited Belmorren Rail with
the purchase. The check handles explicit sources such as “from Summit.”
It cannot infer the buyer from who paid whom.

## Did the check cost us any filing coverage?

| Measure | Original hybrid | With seller check |
| --- | ---: | ---: |
| Buyers with both dates correct at filing | 31/32 | 31/32 |
| Answerable questions answered | 186/192 | 186/192 |
| Wrong yes or no answers | 0/186 | 0/186 |
| Answers before disclosure | 0/64 | 0/64 |
| Yes changed to no after an earlier close | 0/31 | 0/31 |
| Correct yes after moving the close earlier | 31/32 | 31/32 |
| Original and edited question both correct | 308/320 | 308/320 |
| Correct across all trials | 442/448 | 442/448 |

The readers tied for every buyer (p = 1). Both withheld all 256 answers
with insufficient evidence. Two original closing passages named a seller
with “from.” Both readers correctly recognized the purchases by
[Hillenbrand](https://www.sec.gov/Archives/edgar/data/1417398/000141739824000060/hi-20231231.htm)
and [FAT Brands](https://www.sec.gov/Archives/edgar/data/1705012/000162828024020074/fat-20240331.htm).
The filing sample tells us about coverage on selected passages. It
cannot tell us how often seller mistakes occur in search results.

The six unanswered questions with enough evidence came from two deals.

- [Webster Financial](https://www.sec.gov/Archives/edgar/data/801337/000080133724000007/wbs-20231231.htm)
  used “Sterling” in the dated sentence and “Sterling Bancorp” in the next
  sentence. Both readers withheld on the original and the earlier close
  at both deadlines.
- [Churchill Downs](https://www.sec.gov/Archives/edgar/data/20212/000002021224000055/chdn-20231231.htm)
  named Ellis Park Racing & Gaming. Both readers answered correctly on
  the filing. The model rejected the rewritten passage at both deadlines.

In development, the check fixed the [original fictional error](acquisition_grammar.md#separate-test-of-grammatical-distinctions)
and preserved all 2,688 decisions on 192 earlier buyers. The new sample is
now public for regression testing. Live search and research answers are unchanged.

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

## Reproduce the results

The [frozen revision](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/815cec1b554843fd669a8c336e71dfe03346d61d)
records the scoring code and protocol before the first run. The
[manifest](../../data/evals/results/temporal-hybrid-v5/manifest.json)
records the model, package versions and file hashes. Replay the saved
scores without installing the model.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_temporal_entailment.py tests/unit/fdre/test_local_nli.py
```

To repeat inference, follow the [local model setup](local_nli.md#reproduce-the-results)
first. Run these commands from the repository root.

```sh
work=$(mktemp -d)
sample=data/evals/results/temporal-hybrid-v5
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
run_seller_study() {
  uv run --no-sync --with torch==2.9.1 --with transformers==4.57.6 python "$@"
}
run_seller_study -m scripts.benchmarks.local_nli --direction \
  --input "$sample" --output "$work/first_run.jsonl" > "$work/direction.json"
run_seller_study - "$sample" "$work" <<'PY'
import json
import sys
from pathlib import Path
from fdre.evals.local_nli import contrast_predictions, direction_controls, local_predictor

sample, work = map(Path, sys.argv[1:])
predict = local_predictor()
controls = direction_controls(sample, predict)
pairs = contrast_predictions(sample / "pairs.json", predict, direction=True)
for name, results in [("control_results.json", controls), ("pair_results.json", pairs)]:
    (work / name).write_text(json.dumps(results, indent=2) + "\n")
PY
for file in first_run.jsonl control_results.json pair_results.json; do
  cmp "$work/$file" "$sample/$file"
done
cmp "$work/direction.json" apps/web/app/lab/direction.json
```

The filing run took 5.3 seconds on an Apple silicon Mac with the model
cached. Both readers shared 63 distinct model inputs. A second offline
run reproduced every file above byte for byte on that machine. The lab
displays [saved results](../../apps/web/app/lab/direction.json). The
check adds no hosted service, paid requests or model dependencies to CI.
