# A supported claim can still miss the question

The checked 7B reader answered 33 of 144 filing questions. Two automated
reviewers found support for all 33 claims. **Only 29 answered the question
correctly.** For example, a Kroger filing gave separate counts of stores
with pharmacies and stores with fuel centers. The question asked how many
had both. Repeating both counts left the intersection unknown.

[Review four development examples](https://kenchengkc.github.io/temporal-correctness/claims.html)
or inspect the [question-level results](../../data/evals/claim_support/outcomes.csv).
The serving reader remains extractive. Generation and claim checks run in the
evaluation CLI.

## Five readers on the same evidence

The [fixed protocol](../../data/evals/claim_support/README.md) specified
108 answerable questions and 36 requests that should be declined. The 72
target issuers were absent from earlier development targets. They were in
the index and could be in model training data. Model-assisted authors used
the filings to write questions before seeing predictions. Treat the published
questions as regression cases from here on.

Each row uses the first full capture. Each emitted answer had one claim
and one citation. Unsupported and unclear counts are among emitted answers.
The last two columns use every question of the indicated kind, including
search failures.

| Reader | Emitted / 144 | Unsupported | Unclear | Reference cited / 108 | Supported and correct / 108 | Correct declines / 36 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Extractive | 76 | 2 | 1 | 34 | 33 | 14 |
| Qwen2.5 0.5B | 57 | 40 | 1 | 15 | 8 | 19 |
| 0.5B checked | 19 | 3 | 0 | 7 | 6 | 29 |
| Qwen2.5 7B | 34 | 2 | 0 | 25 | 28 | 34 |
| 7B checked | 33 | 0 | 0 | 27 | 29 | 34 |

A reference hit requires a labeled passage. Another passage can also support
a correct answer. The extractive reader had the highest yield on answerable
questions but answered 22 of the 36 unavailable requests. The checked 7B
reader answered two. Its other two errors were an R&D change in place of a
total and a share repurchase figure missing the millions scale.

### The effect of checking the citation

The [checker](../../src/fdre/evals/attribution.py) tests each sentence for
compatible numbers, currencies, units and selected opposing terms, then
requires a local entailment score of at least 0.90. If the chosen passage
fails, a numeric claim can move to exactly one supporting passage from the
same issuer and filing in the original context. Otherwise the reader declines.
A matching number alone can be misleading. On a development question, AMD's
tax benefit became an expense with the same magnitude.

* **7B passed the paired citation check.** The checker changed two citations
  and declined one answer. For Accenture, it moved a claim about $38 billion
  from a passage about recognition percentages to the passage reporting the
  amount. For FirstEnergy, both passages supported the claim but only the
  replacement matched the label. For Seagate, the answer named the right
  executive but its citation did not identify that role. Declining it reduced
  correct answers regardless of support from 30 to 29. Supported and correct
  answers rose from 28 to 29. One gain is too little to establish superiority.
* **0.5B failed.** It changed seven citations and declined 38 answers.
  It lost ten previously matching citations and gained two. Four supported,
  correct answers disappeared and two were gained. The lower unsupported
  count concealed a drop in useful answers. The [paired results](../../data/evals/claim_support/results.json)
  include every affected question ID and the actual comparison exit codes.

Two blinded automated passes agreed on 166 of 168 unique claim and evidence
pairs. The disagreements involved an issuer heading and an incomplete phrase
from the instructions. Two other passes, given the target and excerpt instead
of the chosen citation, agreed on 158 of 159 distinct answers. An extra detail
in an acquisition answer was unresolved. All three disagreements count as
unclear. The reviewers used the same model family and can share errors.
There was no independent human adjudication.

## Why the reader saw so little evidence

We used the [base snapshot](answer_replay.md#corpus-and-cutoff) of 289 filings,
388,217 passages and 64-dimensional local hash vectors at July 1, 2026 UTC.
All five runs had identical candidates, ranking, gate decisions and context.
Search found a labeled passage for **45 of 108** questions. All 45 survived
ranking. Neighbor expansion recovered two more and the gate blocked one,
leaving **46** with a reference in context.

We replayed the original query preprocessing and SQL filters against the
snapshot's labeled chunk IDs. Of the 63 initial search misses, 55 excluded
the reference by filing date, one required a table and seven had an eligible
passage outside the returned candidates. Two of those seven were the neighbor
recoveries. A 2025 observation often appears in a filing published in 2026.
Two Berkshire searches also interpreted the A in BRK-A as Agilent.

New exports write `scope.jsonl` alongside the traces. After each answer span
closes, [the audit](../../src/fdre/evals/answer_trace.py) checks each active
filing filter independently against the reference IDs. A query can have more
than one blocker. No answer key goes to the reader.

| Status | Meaning |
| --- | --- |
| `hit` | Search returned a reference. |
| `filtered` | Every reference failed at least one filing filter. Inspect `excluded_by` for the fields by chunk ID. |
| `eligible_miss` | At least one reference passed the filing filters but search returned none of the references. This alone cannot distinguish indexing from ranking problems. |
| `no_reference` | There was no reference in the snapshot. Check the roster for a missing source or expected abstention. |

## A separate test of the date fix

The [answer preprocessor](../../src/fdre/retrieval/preprocess.py) recognizes
more operating and period-end questions for a single issuer. It can include
a filing whose reporting period ended in the inferred year. Disclosure
constraints retain the filing window. Known share-class symbols stay together.
The rule uses language cues and year bounds. Use explicit structured cutoffs
for historical research. A natural-language date alone cannot enforce an
intraday availability boundary.

A separate model-assisted pass prepared [16 new pairs](../../data/evals/claim_support/period-challenge.jsonl)
outside the first study's target issuers. Each pair asks about a 2025 fact in
a 2026 filing, then adds a December 31, 2025 disclosure deadline. We chose
issuers with no eligible filing at that deadline in this snapshot. This tests
a specific failure mode and does not estimate the effect for typical users.

| Extractive reader | Before | After |
| --- | ---: | ---: |
| Questions with every labeled passage filtered out / 16 | 13 | 6 |
| Search hits / 16 | 2 | 9 |
| Matching citations / 16 | 2 | 8 |
| Supported and correct / 16 | 2 | 8 |
| Deadline controls with no candidates and no answer / 16 | 16 | 16 |

The [second review](../../data/evals/claim_support/period-results.json)
agreed on all ten distinct claims for each task. One of the seven new answers
was wrong. It gave company-wide Newmont reserves for a question about a
single mine. The earlier Boeing error also remained.
[Inspect the paired rows](../../data/evals/claim_support/period-outcomes.csv).

An intermediate rule lost a Netflix passage on the 234-question development
suite by interpreting “report in 2023” as a deadline. Narrowing the rule to
dated statements restored the passage. The final version preserved all 234
development hit and miss decisions at every measured stage and emitted the
same claims and citations. One search hit moved from third to first.
The first and final candidates gave identical answers on the
32 follow-up questions. The original five-reader study predates this change.

## Timing and completeness

The primary study read back 864 complete MLflow traces and 2,592 spans,
including one full checked 7B repeat. The repeat matched every first-run
claim digest, citation, clause result and abstention reason. A machine
restart interrupted each attempt at the direct 7B repeat. We stopped GPU
runs and excluded both partial captures. The cause of the restarts is unknown.
The intended three repetitions per reader were incomplete.

| First capture | Retrieval p95 (ms) | Answer p50 (ms) | Answer p95 (ms) |
| --- | ---: | ---: | ---: |
| Extractive | 70.13 | 43.03 | 74.41 |
| 0.5B | 75.72 | 650.89 | 1,462.94 |
| 0.5B checked | 75.45 | 684.96 | 1,528.52 |
| 7B | 64.18 | 2,755.35 | 7,110.06 |
| 7B checked | 60.10 | 3,193.01 | 60,802.13 |

The first checked 7B capture included long interruptions, with a maximum
of 1,025 seconds. Its repeat measured 6,871.71 ms at p95. We kept both.
These are local wall times on an Apple M5 with 24 GB of memory and PostgreSQL
16.11 with pgvector 0.8.1. Each percentile uses nearest rank over all 144
requests, including early declines. The answer span includes retrieval,
generation when invoked and any support check. Timings exclude model loading,
HTTP, post-run scoring, trace flush and readback. The captures cannot establish
steady-state latency or isolate the overhead of checking.

### Cost of checking one generated claim

We replayed the 91 emitted Qwen claims through `supported_source` on one CPU
thread. Each replay used the original chosen passage and the ordered context
recovered from the frozen database. All 728 decisions across eight runs
matched the checked captures, including the replacement passage IDs.

| Claim source | Claims per run | Classifier calls per run | Calls p95 | Median of run p95s |
| --- | ---: | ---: | ---: | ---: |
| 0.5B | 57 | 120 | 15 | 483.6 ms |
| 7B | 34 | 37 | 2 | 51.6 ms |

When the first citation fails, finding a unique alternative can require
checking many more sentences. The smaller model's answers were more
expensive to verify at the tail. A separate counting pass recorded
completed classifier calls. Timings exclude generation and data loading.
Each pass shuffled the pooled claims with seeds 400 through 407 after
two warm-up calls. See `cpu_replay` in the
[run summaries](../../data/evals/claim_support/results.json).

## Reproduce or review a run

Use the [original reader commit](https://github.com/kenchengkc/the-financial-document-retrieval-engine/commit/f2c2bcf02644601570a9e1ffacfa1711300de8c8)
to reproduce the first study. The [scope instrumentation](https://github.com/kenchengkc/the-financial-document-retrieval-engine/commit/9f8e6c927f584fe6b38d94a97bcf090d8c9be585)
can trace the original filters. Use the [updated filters](https://github.com/kenchengkc/the-financial-document-retrieval-engine/commit/d613e6978167a619b30916baeb3317a2545cb757)
for the follow-up. Set `DATABASE_URL` to a separate [evaluation snapshot](answer_replay.md#capture-and-compare)
and install [Revision Index](https://github.com/kenchengkc/temporal-correctness/blob/main/docs/answers.md).
Use local model directories with these revisions.

| Model | Revision |
| --- | --- |
| mlx-community/Qwen2.5-7B-Instruct-4bit | `c26a38f6a37d0a51b4e9a1eb3026530fa35d9fed` |
| Qwen/Qwen2.5-0.5B-Instruct | `7ae557604adf67be50417f59c2c2f167def9a775` |
| cross-encoder/nli-deberta-v3-small | `fa2804872c3b4bd748f38c0185cc85775361e735` |

Generation was greedy with a 128-token cap. The checked runs require the
pinned local classifier in the Hugging Face cache. On Apple silicon, set
`MODEL` to the local Qwen directory. Use fresh output paths each time.

```sh
export MLFLOW_ENABLE_TELEMETRY=false HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=2
d=data/evals/claim_support
out=data/processed/filing-review
capture() {
  dest=$1
  shift
  uv run --frozen --extra dev --extra data --with mlflow-skinny==3.19.0 \
    --with mlx-lm==0.29.1 --with mlx==0.30.1 --with transformers==4.57.6 \
    --with torch==2.8.0 --with sentencepiece==0.2.1 \
    python -m scripts.benchmarks.answer_traces "$d/holdout.jsonl" \
      --holdout-sha256 4a3f5145d5f2632fed93a9d3615542d1aafab6be9b63ea6ea5992300dbafd610 \
      --cutoff 2026-07-01T00:00:00Z --output-dir "$dest" --review "$@"
}
capture "$out/direct" --model-dir "$MODEL"
capture "$out/checked" --model-dir "$MODEL" --verify-support
uv run --frozen python -m scripts.benchmarks.claim_review prepare \
  "$out/direct/review.jsonl" "$out/checked/review.jsonl" --output "$out/deck.jsonl"
```

Open the prepared deck in the [citation reviewer](https://kenchengkc.github.io/temporal-correctness/claims.html).
It reads files locally. Keep the captures and deck private because they
contain plaintext questions, answers and filing passages. Save the completed
download as `$out/verdicts.jsonl`. This step measures support. Review answer
correctness separately using the protocol above.

```sh
for arm in direct checked; do
  uv run --frozen python -m scripts.benchmarks.claim_review score \
    "$out/$arm/review.jsonl" "$out/verdicts.jsonl" --output "$out/$arm/support.jsonl"
done
revision-answers --corpus "$out/checked/corpus.jsonl" --queries "$out/checked/queries.jsonl" \
  --traces "$out/checked/traces.jsonl" --claims "$out/checked/claims.jsonl" \
  --support "$out/checked/support.jsonl" --baseline "$out/direct/traces.jsonl" \
  --baseline-claims "$out/direct/claims.jsonl" --baseline-support "$out/direct/support.jsonl"
```

For the CPU follow-up, keep the updated and original checkouts side by side.
Set `CHALLENGE` to the absolute path of
[`period-challenge.jsonl`](../../data/evals/claim_support/period-challenge.jsonl)
from the published study. Both code commits predate these questions. Run
this command from each checkout with a different, unused `DEST` directory.

```sh
uv run --frozen --extra dev --extra data --with mlflow-skinny==3.19.0 \
  python -m scripts.benchmarks.answer_traces "$CHALLENGE" \
    --holdout-sha256 fe975660812b2ea4ddfe34f13ac1e94e6e0554c7558e8572879d107137b8f8c9 \
    --cutoff 2026-07-01T00:00:00Z --output-dir "$DEST" --review
```

The [artifact tests](../../tests/unit/fdre/test_claim_results.py) need
neither a database nor model weights.
