# FDRE documentation

| Task | Start here |
| --- | --- |
| Run the project | [Local demo](../README.md#run-the-local-demo) · [PostgreSQL and tests](../CONTRIBUTING.md#develop-with-postgresql) · [Command reference](../scripts/README.md) |
| Trace a result to a filing | [System design](architecture/system.md) · [Feature lineage](architecture/feature_lineage.md) · [SEC source replay](research/sec-source-replay.md) |
| Evaluate search and screening | [Measurements](evaluations/eval_results.md) · [Benchmark design](evaluations/eval_plan.md) · [Holdout policy](evaluations/holdout_policy.md) |
| Reconstruct the S&P 500 | [Security identity and membership](research/historical_universe.md) · [Sources](research/historical_universe_sources.md) · [Identity audit](research/historical-universe/final-identity-closure.md) |
| Verify a study offline | [Experiment bundles](research/experiment-bundles.md) · [Research archive](research/archive.md) |
| Operate the API | [Runtime limits](operations/runtime_limits.md) · [Retrieval telemetry](operations/retrieval_telemetry.md) · [Cost controls](operations/cost_budget.md) |

## Filing lab

The [lab](https://thefdre.com/lab#acquisition-transactions) replays saved decisions about acquisition dates.
The [original experiment](evaluations/temporal_entailment.md) separates what a filing
says from when it became available. Later experiments combine a
[local language model](evaluations/local_nli.md) with [date checks](evaluations/hybrid_nli.md).

To investigate a false confirmation, start with the
[transaction study and reproduction commands](evaluations/acquisition_transactions.md).
Earlier studies isolate [grammar](evaluations/acquisition_grammar.md),
[buyer and seller roles](evaluations/acquisition_direction.md),
[payment recipients](evaluations/acquisition_payments.md),
[ownership transfers](evaluations/acquisition_ownership.md) and
[asset purchases](evaluations/acquisition_scope.md).

[Roadmap](roadmap.md) · [Archived investigations](archive/)
