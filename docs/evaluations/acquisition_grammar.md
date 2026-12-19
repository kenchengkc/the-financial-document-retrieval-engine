# Who bought what, and when?

[View the lab](https://thefdre.com/lab#acquisition-grammar) ·
[Inspect the predictions and parses](../../data/evals/results/temporal-hybrid-v4/first_run.jsonl) ·
[Reproduce the comparison](#reproduce-the-comparison)

**Keep the current hybrid.** It got both closing dates right for 30 of 32
new buyers. Adding grammatical analysis reduced that count to 28. The new
reader lost two buyers and gained none. With only two disagreements, the
paired test is inconclusive (p = 0.50). The new reader failed our
[adoption criteria](#how-we-decide).

## Results on new buyers

| Measure | Current hybrid | Grammar hybrid |
| --- | ---: | ---: |
| Buyers with both answers correct at filing | 30/32 | 28/32 |
| Questions answered when evidence was sufficient | 184/192 | 176/192 |
| Wrong yes or no answers | 0/184 | 0/176 |
| Answers before disclosure | 0/64 | 0/64 |
| Yes changed to no after moving the closing earlier | 0/30 | 0/28 |
| Correct yes after moving the closing earlier | 30/32 | 28/32 |
| Both original and edited questions correct | 300/320 | 280/320 |
| Correct across all trials | 440/448 | 432/448 |

Neither reader reversed an answer or used a closing passage early. Both
withheld all 256 answers where the selected evidence was insufficient.
That includes 42 trials before disclosure and 42 removal trials with no
passage available. The difference in overall accuracy comes from eight
extra decisions to withhold, four
per missed deal across the two deadlines and the date edits.

Of the 28 original deals the new reader recognized, the grammar check
identified a purchase in 11 and a merger in four. The previous checks
handled the other 13. No additional purchase on the real sample came from
the ownership analysis.

### The two extra misses

- [Cactus](https://www.sec.gov/Archives/edgar/data/1699136/000169913624000065/whd-20240331.htm)
  reported buying the FlexSteel business through a subsidiary. The parser
  linked the verb to “Inc.” and attached the company name to that suffix.
  Our role check treated the suffix as a different buyer.
- [Immunome](https://www.sec.gov/Archives/edgar/data/1472012/000155837024008066/tmb-20240331x10q.htm)
  used “or Morphimmune” to introduce a short name. The stricter ambiguity
  check stopped the statement before parsing it. This loss came from a
  safeguard around the parser.

### What both readers missed

[Muncy Columbia Financial](https://www.sec.gov/Archives/edgar/data/731122/000199937124005970/ccfn-10q_033124.htm)
put the date directly after “was completed.” Neither reader linked the bare
date to the merger.
[iQSTEL](https://www.sec.gov/Archives/edgar/data/1527702/000166357724000133/iqst10q_033134.htm)
reported buying 51% of the ordinary shares. The benchmark counts this as
an acquisition. Both readers withhold on a partial share purchase. This
difference in how we define an acquisition matters when interpreting those
scores. Excluding that example after the fact would leave 30/31 and 28/31.
The published score retains it.

## Separate test of grammatical distinctions

In each [fictional pair](../../data/evals/results/temporal-hybrid-v4/pairs.json),
a reader had to confirm the purchase and withhold on a similar statement
that did not establish it.

| Pairs passed | Current hybrid | Grammar hybrid |
| --- | ---: | ---: |
| Buyer and target roles | 2/4 | 3/4 |
| Ownership | 1/4 | 0/4 |
| Which event the date describes | 1/4 | 1/4 |
| Total | 4/12 | 4/12 |

The new reader recognized a court-ordered purchase. It lost a case where
a buyer exercised an option and acquired the target in the same sentence.
Both readers falsely confirmed one of the 12 insufficient statements.
They treated a company named after “acquired from” as the buyer. The
parser attached the masked date to “that,” so the new reader fell back to
the earlier rules. The [saved output](../../data/evals/results/temporal-hybrid-v4/pair_results.json)
includes the words, grammatical labels and links needed to inspect that error.

On the 160 earlier buyers used for development, the final grammar reader got
152 right and the current hybrid got 154. The new sample measures how each
reader interprets selected passages about known parties. It cannot establish
how often search finds the right filing or whether either model encountered
a company during training. The new examples are now public regression cases.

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

## Reproduce the comparison

The [frozen revision](https://github.com/kenchengkc/the-financial-document-retrieval-engine/tree/42d706c454608b13bc24d70929f3fd084b022d6a)
records the code and protocol before scoring. The [manifest](../../data/evals/results/temporal-hybrid-v4/manifest.json)
records file hashes and package versions. With the normal development
environment, replay both studies from the saved parses and scores.

```sh
uv run --no-sync pytest -q tests/unit/fdre/test_acquisition_grammar.py tests/unit/fdre/test_local_nli.py
```

For a fresh inference run on these published cases, first follow the
[local model setup](local_nli.md#reproduce-the-results). Run the following
from the repository root. The parser wheel and optional packages stay
outside the project environment.

```sh
work=$(mktemp -d)
wheel=en_core_web_sm-3.8.0-py3-none-any.whl
release=https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0
curl -fsSL "$release/$wheel" -o "$work/$wheel"
digest=1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85
echo "$digest  $work/$wheel" | shasum -a 256 -c - || exit 1
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
sample=data/evals/results/temporal-hybrid-v4
run_grammar_study() {
  uv run --no-sync --with torch==2.9.1 --with transformers==4.57.6 \
    --with spacy==3.8.21 --with "$work/$wheel" python "$@"
}
run_grammar_study -m scripts.benchmarks.local_nli --grammar \
  --input "$sample" --output "$work/predictions.jsonl"
run_grammar_study - "$sample/pairs.json" <<'PY'
import json
import sys
from pathlib import Path
from fdre.evals.local_nli import contrast_predictions, local_parser, local_predictor

rows = contrast_predictions(Path(sys.argv[1]), local_predictor(), parse=local_parser())
print(json.dumps(rows, indent=2))
PY
```

The SEC comparison took 9.5 seconds on an Apple silicon Mac with cached
models. It used 40 distinct parses and 62 distinct model inputs across the
two readers. A second offline run reproduced the predictions, parses,
fictional results and summary byte for byte on that machine. The site
uses [saved counts](../../apps/web/app/lab/grammar.json). Neither the website
nor CI needs to install the models.
