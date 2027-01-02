# Does the answer resolve the question?

A filing can tell you how many stores had pharmacies and how many had fuel
centers without saying how many had both. A citation check can pass both
counts. [Try the two questions](https://kenchengkc.github.io/temporal-correctness/claims.html#answers)
with the same answer.

## Turn on the local check

The check is experimental and off by default. The API still uses extraction.
For a local trial, set `QNLI` to a directory containing the six files in the
[model manifest](../../src/fdre/answering/local_qnli.py) from
[cross-encoder/qnli-electra-base](https://huggingface.co/cross-encoder/qnli-electra-base/tree/c7dea87c98b2269a935686c31336e97e837cbbeb).
Start the API with the usual database settings and the optional CPU packages.

```sh
ANSWER_RELEVANCE_MODEL="${QNLI:?set QNLI to the model directory}" \
  uv run --frozen --extra data --with transformers==4.57.6 --with torch==2.8.0 \
  uvicorn apps.api.app.main:app
```

The server checks the files at startup and loads the model once per worker.
It won't start with an incomplete or changed snapshot. Unset
`ANSWER_RELEVANCE_MODEL` and restart to turn the check off. Checked responses
use a separate cache key. Declines are never cached.

After verification, the [workflow](../../src/fdre/answering/workflow.py)
sends just the question and final answer to the classifier. A raw logit
below −4 triggers abstention. This threshold is a decision rule, not a
calibrated probability. Inputs over 512 tokens including special tokens
also trigger abstention. The [rules](../../src/fdre/answering/relevance.py)
check for separate counts in place of an intersection, a change in place of
a total, a missing site name and certain decimal dollar amounts without scale.
A rejection clears the answer, citations and confidence. The API keeps the
retrieved passages available for inspection.

See the `check_relevance` step in the API trace or `relevance_check` in
the MLflow answer span. A missing step means the check was disabled or
an earlier stage declined. A pass can still be incorrect or miss the request.
Broad questions can also lose good answers. On a local API fixture,
“Supply constraints may affect product availability.” passed for “What may
affect product availability?” but failed for “What did Apple say about
supply constraints?” Measure losses on your own traffic before enabling it.

## Compare two runs

Use a [separate evaluation snapshot](answer_replay.md#capture-and-compare).
Set `ROSTER` to a holdout JSONL file and `DIGEST` to its
`compute_dataset_sha256` value. Use new output paths. For a development set,
omit `--holdout-sha256`. The evaluation CLI uses `--relevance-model`
independently of the API setting.

```sh
export MLFLOW_ENABLE_TELEMETRY=false HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=2
out=data/processed/relevance
capture() {
  dest=$1
  shift
  uv run --frozen --extra dev --extra data --with mlflow-skinny==3.19.0 \
    --with transformers==4.57.6 --with torch==2.8.0 \
    python -m scripts.benchmarks.answer_traces "$ROSTER" \
    --holdout-sha256 "$DIGEST" --cutoff 2026-07-01T00:00:00Z \
    --output-dir "$dest" --review "$@"
}
capture "$out/before"
capture "$out/after" --relevance-model "$QNLI"
review() {
  uv run --frozen python -m scripts.benchmarks.claim_review "$@"
}
review prepare "$out/before/review.jsonl" "$out/after/review.jsonl" \
  --output "$out/claims.jsonl"
review prepare --relevance "$out/before/review.jsonl" "$out/after/review.jsonl" \
  --output "$out/answers.jsonl"
```

The [citation reviewer](https://kenchengkc.github.io/temporal-correctness/claims.html)
opens `claims.jsonl`. Judge whether each source supports the claim.
Open `answers.jsonl` separately and judge whether each answer addresses
the requested fact, scope, period and units. Save the two downloads as
`$out/verdicts.jsonl` and `$out/answer-verdicts.jsonl`. Keep plaintext
captures, decks and votes private. Identical examples across runs need
one verdict per task. A changed answer needs a new review even if its
list of distinct claims is unchanged.

```sh
for run in before after; do
  review score "$out/$run/review.jsonl" "$out/verdicts.jsonl" \
    --relevance "$out/answer-verdicts.jsonl" --output "$out/$run/support.jsonl"
done
revision-answers --queries "$out/after/queries.jsonl" --corpus "$out/after/corpus.jsonl" \
  --traces "$out/after/traces.jsonl" --claims "$out/after/claims.jsonl" \
  --support "$out/after/support.jsonl" --baseline "$out/before/traces.jsonl" \
  --baseline-claims "$out/before/claims.jsonl" --baseline-support "$out/before/support.jsonl"
```

[Revision Index](https://github.com/kenchengkc/temporal-correctness/blob/main/docs/answers.md#check-whether-the-answer-addresses-the-question)
reports `summary.relevance.supported_nonresponsive` and the number of
supported, responsive answers on answerable questions. Exit 1 means a
paired check regressed, even when the net result improved. Check
`changes.relevance.regressions` along with citation, clause and support
losses. Exit 2 means the inputs could not be scored. Only a separate
accuracy review can tell whether a responsive answer was correct.
