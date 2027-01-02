# Where filing evidence disappears between search and the answer

In an early pilot on 125 share-count questions, citation hits rose from 34
to 111. One answer got worse. The question asked how many Ventas shares
were outstanding on February 3, 2026. The retriever ranked the cover
disclosure first. The reader still chose 475 million from a trading
summary. The exact count was
**474,965,224**. The summary also mentioned 2,927 stockholders, enough to fool a
rule that looked for any integer in the sentence.

The paired check rejected that change despite an aggregate gain. The reader
now prefers a share count tied to the requested observation date. The
[regression test](../../tests/unit/fdre/test_answer_workflow.py) includes a
rounded summary, an unrelated dollar amount and an exact count for a different day.

[Replay four recorded questions offline](https://github.com/kenchengkc/temporal-correctness/blob/d29d3bbd4b86fa4e8c5a78e29c082342b8d0c6b8/docs/answers.md#replay-four-filing-questions)
to see a search miss, a wrong citation, an unsupported recommendation and
a question that stayed wrong. These are separate runs on the Nike, Costco and
NVIDIA filings, using 1,347 passages.

## Results on 234 development questions

Each row compares the same 229 answerable questions and five expected
abstentions. All four configurations improved from **2/5 to 5/5** expected
abstentions. The latency columns show the median of eight run-level p95s in
milliseconds. Each run includes all 234 questions.

| Corpus and encoder | Citation hits / 229 | Clause hits / 229 | Retrieval p95 (ms) | Answer p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| Base, local hash | 45 → 156 | 35 → 150 | 229.1 → 77.3 | 233.5 → 82.3 |
| Base, MiniLM | 40 → 166 | 29 → 159 | 267.9 → 174.5 | 272.8 → 185.7 |
| Expanded, local hash | 41 → 153 | 33 → 148 | 1,242.7 → 292.4 | 1,247.8 → 301.0 |
| Expanded, MiniLM | 34 → 154 | 26 → 147 | 1,355.0 → 423.9 | 1,360.0 → 433.3 |

The share-count questions account for **96 of the 120** additional citation
hits on expanded MiniLM. On the other 104 answerable questions, citations
rose from 8 to 32 and exact clauses from 4 to 25. The share results would
overstate performance on a workload dominated by open-ended filing questions.

### Where expanded MiniLM still misses

Counts show questions with a matching passage at each stage. Context can
gain a match through an adjacent passage. The last column checks the words
in the answer.

| Question set | Answerable | Search | Ranked | Context | Cited | Clause |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Retrieval development | 75 | 19 → 28 | 19 → 28 | 21 → 29 | 7 → 20 | 4 → 13 |
| Filing facts | 16 | 3 → 10 | 3 → 10 | 3 → 10 | 1 → 8 | 0 → 8 |
| Outstanding shares | 125 | 66 → 123 | 57 → 122 | 58 → 123 | 26 → 122 | 22 → 122 |
| Annual amounts | 13 | 0 → 8 | 0 → 7 | 0 → 7 | 0 → 4 | 0 → 4 |

Of the **75** remaining citation misses, 18 lack a matching reference in
the snapshot, 40 miss in search, two lose the passage during ranking and
15 cite something else despite a match in context. Seven more answers cite
the reviewed passage but omit the exact clause.

A separate share-count check found the expected integer, date, words
“common” and “outstanding” in the answer and the expected filing in the
citations for 22 → 124 of 125 cases. This ignores commas and allows different
wording. It cannot establish that all the words refer to the same quantity.

### Repeated runs and latency

The [per-question results](../../data/evals/answer_replay/outcomes.csv)
give the first matching rank at each stage. A blank means no hit. A clause
value of 1 means the claim contained the excerpt. For missing references,
the diagnosis column gives the specific reason. The
[run summaries](../../data/evals/answer_replay/results.json) include the
snapshot and evaluation digests, counts by set and p50, p95 and p99 for
each run. The profile names use `small` for base, `large` for expanded,
`local` for local hash and `neural` for MiniLM.

We read back **14,976 traces and 44,928 spans** from MLflow 3.19.0.
All 32 paired comparisons preserved every previously passing question at
each measured stage, including expected abstentions and clause hits. A
passage can move down the ranking and still pass this check.
Diagnoses, first matching ranks, cited IDs and emitted claims were stable
across the eight repeats of each version and configuration.

The eight saved baselines were recorded alongside an earlier candidate.
We repeated the final candidate eight times afterward. The timing order was
not randomized. On expanded MiniLM, answer p95 ranged from 1,309 to 1,500 ms
before and 428 to 483 ms after. Two later refinements for keyword-only
headings and revenue policy questions received a separate pass over all
four configurations. All 936 outcomes matched. These runs, the small offline
example and exploratory pilots are excluded from the timings and totals.

Each percentile uses the nearest rank of the MLflow span durations.
Retrieval includes preprocessing, query encoding, search and ranking.
The enclosing answer span adds the gate, neighbor expansion and, where
applicable, extraction and citation verification. These local measurements
include span instrumentation and exclude HTTP handling, label scoring,
the final trace flush and readback. One caller ran against PostgreSQL 16.11
with pgvector 0.8.1 over a local socket on an Apple M5 with 24 GB of memory.

Both encoders used exact vector search. The CLI uses 64-dimensional local
hash embeddings. The additional study used the
[pinned MiniLM encoder](https://github.com/kenchengkc/temporal-correctness/blob/9eef2871cbe6d236384707b5b578385fe19b62f2/examples/minilm.py)
for both passages and queries. An evaluation harness supplied the provider
to the same workflow through a warm Python worker over JSON lines. It used
384 dimensions, mean pooling, unit normalization, a 256-token cap and two
CPU threads. MiniLM is an experimental configuration outside the export CLI.

## What the scores measure

A **citation hit** means a final citation points to one of the passages matching
the reference filing, section and normalized excerpt. A **clause hit** additionally
requires the reviewed excerpt in the claim itself. Normalization ignores case
and whitespace. On either side, missing section metadata permits an accession
and quote match. A changed nonempty section remains a mismatch.

These checks measure evidence use. A correct paraphrase, a duplicate disclosure
or an equivalent figure elsewhere in the filing can miss the reference. A
verbatim excerpt can omit an important qualification. The results are
development measurements. They do not estimate accuracy on unseen questions.

## Four question sets

| Set | Cases | How to interpret it |
| --- | ---: | --- |
| [Retrieval development](../../data/evals/retrieval_benchmark.jsonl) | 80 | 75 passage labels and five expected abstentions. Many prompts repeat the beginning of the target passage. |
| [Filing facts](../../data/evals/answer_replay/filing_facts.jsonl) | 16 | Natural questions about amounts, changes, names and qualifications. Each target is an answer-bearing clause in a narrative passage. |
| [Outstanding shares](../../data/evals/answer_replay/share_counts.jsonl) | 125 | One issuer per question. The date is the observation date on the cover, which can differ from period end and filing date. |
| [Annual amounts](../../data/evals/answer_replay/annual_amounts.jsonl) | 13 | Annual narrative amounts checked against a consolidated, signed USD fact in the same filing's inline XBRL. |

The last three sets are source-derived development probes. They were frozen
before their first runs and then used for diagnosis. [Source keys](../../data/evals/answer_replay/sources.csv)
record the expected answers. Append the XBRL fragment to the primary URL for
the tagged cell. The narrative and structured values come from the same
filing. The share-count set uses narrative disclosures only. Its repeated
question forms account for more than half the workload, so report each set
separately.

The original 40 published holdout questions were excluded. The older
[Recall@10 study](eval_results.md#retrieval-benchmark) has a different
corpus, split and endpoint.

## Corpus and cutoff

The [manifest](../../data/evals/answer_replay/filings.csv) lists the public SEC
primary URLs, original byte digests, filing dates, periods and availability
times in insertion order. The base corpus contains 289 verified 10-K and
10-Q filings from 243 issuers, with 388,217 passages. FDRE rejected 24 of 313
candidate filings at cover verification, including nine referenced filings. Multiple registrants
on a cover are one reason a filing can fail. Nine more labeled passages
appeared under different section names. All 18 stay in the denominator.
The expanded corpus adds 435 quarterly and annual filings from 52 of the
development issuers, filed from January 2024 through May 2026. The expanded
index contains 736,127 passages. This tests whether the reader can distinguish
similar disclosures from the same issuer.

Both databases are immutable snapshots at **2026-07-01 00:00 UTC**. Each
chunk ID has revision 1 within its snapshot. The cutoff applies to the full
snapshot, including distractors and structured facts that can open a gate.
Queries with individual `as_of` overrides are rejected. This experiment does
not reconstruct a separate historical index for each question.

Source preparation used [FDRE's cover checks and chunker](../../src/fdre/ingestion/keyword_import.py).
For a reproduction from raw files, verify each primary byte digest before
parsing. Keep the later availability timestamp where submission metadata and
the archive differ. Insert the base filings in manifest order, then append
the additional filings to a copy. Index every chunk. These databases contain
no imported company-facts rows. The XBRL comparison above supplied evaluation
labels only. A new download can differ from the recorded bytes. Give a
changed corpus its own baseline.

## What changed

* The answer path uses the original issuer-scoped question for hybrid search.
  Previously, issuer names and generic finance terms could dominate passage
  scores after the issuer was already selected. BM25 rescoring runs over the
  lexical candidate pool. The public search endpoint keeps its existing
  fusion settings.
* Seven copies of one Honeywell heading pushed the target to rank 11 in
  an intermediate run, beyond the ten-candidate limit. For one issuer the
  answer path keeps the best copy of repeated titles and section headings.
  The passage moved to fifth and the answer included the clause. Body
  passages stay distinct even when their text matches.
* An activity year can be the reporting year of a filing released the next
  year. For a single issuer, reporting-period questions can include filings
  whose period end lies in the inferred window. Questions about availability
  or filing dates keep their date bounds. Explicit search filters are unchanged.
* The reader scores individual sentences using distinct query terms and
  adjacent terms, preserving retrieval order on ties. Dated share counts and
  requested financial amounts have additional checks. A nearby passage must
  satisfy the original filters. An attached negative sign survives extraction.
* The gate recognizes requests for closing-price forecasts, predicted trading
  ranges and direct trading recommendations. These questions previously
  received unrelated filing excerpts.

## Capture and compare

Use a separate PostgreSQL evaluation database with pgvector, SEC documents,
UTC availability times and 64-dimensional `local_hash` embeddings. Set
`DATABASE_URL` explicitly. The exporter uses a read-only, repeatable-read
transaction and a temporary local MLflow store. The sample demo has no SEC
lineage and is ineligible. For an offline smoke test, run the SDK test below.

```sh
uv run --frozen --extra dev --extra data --with mlflow-skinny==3.19.0 \
  python -m pytest -q tests/unit/fdre/test_answer_snapshot.py

probes=data/evals/answer_replay
MLFLOW_ENABLE_TELEMETRY=false uv run --frozen --extra dev --extra data \
  --with mlflow-skinny==3.19.0 python -m scripts.benchmarks.answer_traces \
  data/evals/retrieval_benchmark.jsonl "$probes/filing_facts.jsonl" \
  "$probes/share_counts.jsonl" "$probes/annual_amounts.jsonl" \
  --cutoff 2026-07-01T00:00:00Z --output-dir data/processed/after
```

The [instrumented baseline](https://github.com/kenchengkc/the-financial-document-retrieval-engine/commit/9ded2577206042502514792bf80ae154ca91611b)
preserves the original answer behavior. Run the same command in that
checkout with a different destination. Keep the database and question order
fixed. The CLI uses local embeddings, PostgreSQL lexical search, eight ranked
passages, a one-passage neighbor window, the extractive generator and the
citation verifier. It does not call a paid service.

[Install Revision Index](https://github.com/kenchengkc/temporal-correctness/blob/9eef2871cbe6d236384707b5b578385fe19b62f2/CONTRIBUTING.md#set-up-a-checkout)
and point these variables at the two exported directories.

```sh
before=data/processed/before
after=data/processed/after
cmp "$before/queries.jsonl" "$after/queries.jsonl" &&
revision-answers --corpus "$after/corpus.jsonl" --queries "$after/queries.jsonl" \
  --traces "$after/traces.jsonl" --claims "$after/claims.jsonl" \
  --baseline "$before/traces.jsonl" --baseline-claims "$before/claims.jsonl" \
  > data/processed/answer-report.json
```

Each question runs once per capture. Three nested spans record the answer,
ranked retrieval and merged candidates. The exporter flushes MLflow and
reads each trace back by ID. It writes passage references, decisions and
digests without exporting the question, passage or generated answer text.
The workflow receives only the prompt, never the expected issuer, section,
passage or abstention label. The exporter writes the full question roster
before the first query so that a missing trace cannot silently lower the
denominator.

[Revision Index](https://github.com/kenchengkc/temporal-correctness/blob/9eef2871cbe6d236384707b5b578385fe19b62f2/docs/answers.md)
checks every span, parent relationship, reference, cutoff and digest. It
returns 1 for a lost citation hit, expected abstention or clause hit even
when the total improves. It returns 2 for invalid input, including missing
traces or a different snapshot. A neighbor can rescue a ranking miss, so
earlier-stage losses are reported separately. To require zero losses at
every stage as in this study, also run the check below after a successful
comparison. Keep exports private unless you have reviewed their contents.

```sh
python - <<'PY'
import json
from pathlib import Path

report = json.loads(Path("data/processed/answer-report.json").read_text())
for stage, change in report["changes"]["stages"].items():
    if change["regressions"]:
        raise SystemExit(f"{stage} lost evidence for {change['regressions']}")
PY
```
