# Operating Cost Budget

FDRE has a **hard recurring infrastructure budget of $15/month** and a **normal operating target of $10/month or less**, leaving headroom for usage variance and provider pricing changes.

This budget is an engineering constraint. A feature that requires additional recurring infrastructure is not production-ready for FDRE unless an existing service can be reduced or removed to keep the total inside the cap.

## Cost principles

1. **No service for optics.** Do not add Redis, Kafka, a separate vector database, a search cluster, a warehouse, or a monitoring SaaS unless a measured requirement cannot be met economically by the existing stack.
2. **Reuse before scaling.** Reuse database pools, provider clients, HTTP connections, immutable lookup indexes, and cached deterministic results before increasing compute or adding services.
3. **Avoid unnecessary paid model work.** Historical research data should not be bulk-embedded unless retrieval quality requires it. Cache/reuse deterministic results and preserve provider rate limits.
4. **Keep batch work bounded.** Ingestion and research workflows should be incremental, resumable, and able to skip unchanged work.
5. **Storage growth must preserve research value.** Prefer compact representations such as `halfvec` and Parquet when they preserve correctness and reproducibility.
6. **Cost changes are reviewed like correctness changes.** Pull requests that can change recurring spend must state the expected direction and the resource that drives it.

## Paid indexing approval

Paid document indexing is disabled by default. Enable it only for a run the owner explicitly
requests. Both ingestion workflows require the manual `allow_paid_indexing` checkbox; a scheduled
run has no approval, and approval does not carry over to chained S&P batches. Keep the scheduled
SEC ingestion workflow disabled while its provider is paid unless the operating policy changes.
Existing search remains available; query embeddings can still incur small provider charges.

The Python providers also block document embedding unless
`PAID_EMBEDDING_INDEXING_ENABLED=true`. The ticker pipeline checks this before database changes.
For an approved local run, set that variable only on the command and set
`EMBEDDING_COST_PER_MILLION_TOKENS` to the verified current provider price. Do not put an enabled
flag in a shared production environment. Paid indexing rejects a zero price so receipts cannot
silently label paid work as free. GitHub workflows read the price from the repository variable
with the same name. Their existing incremental selection continues to skip matching embeddings.

These controls prevent unattended paid indexing; they are not an account-wide dollar cap.
Voyage's invoice is authoritative: stored token counts are word-based estimates, and credits,
provider tokenization, query usage, retries, and taxes can differ from those estimates.

## Weekly filing imports

[SEC filing checks](../../.github/workflows/weekly-filings.yml) runs daily at
09:27 UTC. Manual runs only check the SEC index. The check lists reports from
the past week and uses no database or model credentials. Run it locally with
`SEC_USER_AGENT` set and `python -m scripts.ingestion.weekly_filings`.

Saturday imports default to off. After reviewing the [pilot](../evaluations/weekly_filings.md)
and the current month's costs, set the GitHub Actions repository variable
`KEYWORD_IMPORT_MONTH` to the current UTC month in `YYYY-MM` format only if
projected total spending including these imports stays below $10. Clear it to
pause imports. Approval expires at month end. The importer checks the month
again before opening a database connection. It never receives Voyage credentials.
Keep the older paid ingestion workflows disabled.

Allow for up to five 12-minute jobs in a month, database idle time, storage
growth and other users of the project. The month check does not read the
Neon invoice or cap unrelated spending. If the forecast is uncertain, leave
the variable unset. A daily index check alone does not change search results.

Each approved run compares SEC filing IDs with existing records. It processes
newer reports first, up to 64 filings, 50,000 passages or 128 MiB of source
HTML, whichever comes first. The first run starts at November 2, 2026.
Later runs revisit eight days for delayed filings. If the backlog spans more
than 92 days, the importer also checks the latest two weeks. Watch the
`deferred` count and `resume` date in the job log. A busy filing season can
produce more filings than a batch can take.

The run saves passages, counts and progress in one transaction. A failed batch
leaves those records unchanged. Check the reported filing and rerun the scheduled
job after resolving the failure. Replaying a completed check skips the batch.
The text importer leaves Company Facts on its own schedule. Financial filters
still require reported figures for the latest period.

## Budget guardrails

| Level | Monthly recurring spend | Action |
| --- | ---: | --- |
| Target | `<= $10` | Normal operation |
| Warning | `> $10` | Review database, compute, model, and egress usage before adding workload |
| Hard cap | `$15` | Do not add recurring capacity; reduce or defer nonessential workload |

Vendor prices and free-tier allowances change over time, so this document intentionally does not freeze provider price tables. Billing dashboards are the source of truth for actual spend.

## Preferred optimization order

When cost or latency rises, optimize in this order:

1. eliminate duplicate work and unnecessary provider calls;
2. reuse clients/connections and immutable lookup state;
3. improve query/index efficiency;
4. batch or schedule noninteractive work;
5. reduce retained representation size where correctness is unchanged;
6. only then consider additional paid infrastructure.

## Protected research controls

The cost ceiling must not be met by weakening:

- point-in-time filtering;
- survivorship-bias protections;
- source and feature lineage;
- fail-closed identity/evidence behavior;
- frozen evaluation artifacts;
- benchmark and OOS methodology;
- required tests or CI validation.

A cheaper result that cannot be reproduced or trusted is not an optimization.
