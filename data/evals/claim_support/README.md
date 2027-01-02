# Filing claim evaluation protocol

Use the [base snapshot](../answer_replay/filings.csv) of 289 SEC filings at
2026-07-01 00:00 UTC, with 64-dimensional local hash vectors. The reporting
unit is a question. Keep every question in the denominator, including those
with no retrieved evidence.

| Split | Questions | Canonical dataset SHA-256 |
| --- | ---: | --- |
| [Development](development.jsonl) | 48 | `b07e25d96bd0129289925c9518af2cf8a89af48f210505dbf50c6aef1125b784` |
| [Holdout](holdout.jsonl) | 144 | `4a3f5145d5f2632fed93a9d3615542d1aafab6be9b63ea6ea5992300dbafd610` |

The development split combines prior filing questions with ten unsupported
requests. The holdout contains two new questions for each of 72 issuers
outside the prior answer-replay development targets. Three separate authoring
passes used SEC narrative passages and no system predictions. For 108
questions, the short target occurs in the supporting excerpt. These cover
54 monetary amounts, 27 other numbers and 27 text answers. The remaining 36
ask for unavailable information. Each includes the reason to decline.

Questions, reference passages and short targets are model-authored with
source checks. The split holds out questions and target issuers from
development, not from the search index or model pretraining. It becomes a
public regression set after the first evaluation. Preserve the first results.
Use another set to assess later tuning.

## Fixed comparisons

Compare greedy Qwen2.5-7B-Instruct (MLX, 4-bit) with and without the citation
check. Run the same comparison on Qwen2.5-0.5B-Instruct. Include the existing
extractive reader. All arms receive the same retrieval settings. Keep the
serving default unchanged. Use the first complete capture per arm for quality.
Repeat for latency and stability. Do not pick the best repeat.

The checked reader verifies the proposed claim against individual sentences
using financial quantity checks and a local DeBERTa entailment score of at
least 0.90. If the original citation fails, a numeric claim can move to one
uniquely supporting passage in the same filing and original context. Otherwise
decline. Never change a generated claim or give the reader a label.

## Review rules

* Judge whether every material assertion in each emitted claim follows from
  its cited evidence, including identity, period, sign, magnitude and units.
  Use the question to interpret fragments. A related passage does not establish
  support. Mark missing or contradictory evidence unsupported. Reserve unclear
  for genuinely ambiguous evidence.
* Present deduplicated claim, question and cited evidence triples in blinded
  order without the treatment or answer key. Use two separate automated review
  passes. Count agreement on supported or unsupported as that verdict and
  disagreements as unclear. Count unclear as unverified.
* Score answer correctness separately against the reference question, target
  and excerpt, without showing the reader identity or its selected citation.
  Require an answer to the question with the right scope and no materially
  wrong additions. Allow equivalent units and paraphrases. Require agreement
  by two review passes. Treat disagreement as unresolved. Abstentions have
  no emitted claim.
* Report supported and correct answers per 108 answerable questions,
  unsupported and unclear outputs, answer volume, and expected abstentions
  per 36. Include passage hits separately. Abstaining on all questions cannot
  improve supported and correct answer yield. Model reviews may share errors.
  Report review agreement and inspect discrepancies.
* Use Revision Index to compare each checked run with its own direct
  baseline. Report all losses even when total support increases. A lost
  reviewed citation or newly unverified answer blocks promotion.

## Recorded outcomes

The [study](../../../docs/evaluations/claim_support.md) explains the
[first captures](outcomes.csv) and [run summaries](results.json).
`small` and `large` identify the 0.5B and 7B readers. A blank rank means no
reference match. `clause_hit` requires the labeled excerpt in a claim tied
to the right source. The two votes for each task are combined under the
rules above. Blank votes indicate an abstention. `supported_correct` is 1
only for an answerable question that passed both reviews.

The [reporting-period challenge](period-challenge.jsonl) is a separate
follow-up with 16 pairs and canonical digest
`fe975660812b2ea4ddfe34f13ac1e94e6e0554c7558e8572879d107137b8f8c9`.
It uses the same review rules. [Outcomes](period-outcomes.csv) and
[results](period-results.json) compare the extractive reader before and
after changing query filters. Both datasets are now public regression sets.
The [consistency tests](../../../tests/unit/fdre/test_claim_results.py)
recompute counts directly from the votes and ranks.
