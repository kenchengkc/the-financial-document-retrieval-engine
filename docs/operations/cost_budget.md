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
09:27 UTC. Manual runs default to checking the SEC index. The check lists reports from
the past week and uses no database or model credentials. Run it locally with
`SEC_USER_AGENT` set and `python -m scripts.ingestion.weekly_filings`.

Saturday imports default to off. Set the GitHub Actions repository variable
`KEYWORD_IMPORT_MONTH` to the approved UTC month in `YYYY-MM` format. Clear it
to pause imports. Approval expires at month end. Keep the older paid ingestion
workflows disabled. The weekly job receives no Voyage key.

Before opening PostgreSQL, the importer estimates the full month's Neon bill
from spending so far. It allows for two hours of billing delay and adds
[29 cents per remaining Saturday](../evaluations/weekly_filings.md#planning-a-five-saturday-month),
including today's run. Earlier imports already count toward the observed rate,
so the estimate can run high. If it exceeds $10, the job checks the SEC index
only and tries again the next approved Saturday. Search and Screen keep using
the existing filings. Other usage can still push the bill above $10.

GitHub Actions reads the organization's [current invoice](https://neon.com/docs/introduction/spending-limits)
directly from Neon. Set the repository variable `NEON_ORG_ID` and store a
[Neon API key](https://neon.com/docs/manage/api-keys) with organization billing
read access in the Actions secret `NEON_BILLING_API_KEY`. Use the least access
available. The importer only reads billing data. Leave account-wide suspension
off to keep search and Screen available.

To verify access, open **SEC filing checks**, choose **Run workflow** and select
**Verify Neon billing access and forecast without importing**. This reads only
billing data. If access fails, check the key and organization ID. Scheduled jobs
skip the import when the invoice is unavailable, belongs to a different month
or is more than six hours old. The workflow logs the reason without publishing
the invoice or key.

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

### Verify one import on GitHub

Set the Actions variables `KEYWORD_VERIFY_DATE` to a Saturday in UTC
(`YYYY-MM-DD`) and `NEON_PROJECT_ID` to the project that holds the filings.
The date expires on its own. Only a run that adds filings on that date starts
verification. Open the run summary in **SEC filing checks** for the results.
A paused or empty import has no batch to verify.

GitHub can [delay or drop scheduled runs](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
For a Saturday that needs a backup, first confirm that Railway deployed the
latest commit on `main`. [Railway waits for GitHub Actions](https://docs.railway.com/deployments/github-autodeploys#wait-for-ci)
and skips the deployment after two hours. Starting a long timer on the same
commit before deployment finishes can cause that timeout. Both the backup
and verification timers check the API deployment first. If GitHub cannot
confirm it, the run summary explains why the timer was skipped. The scheduled
import still follows its usual budget checks.

Set the `filing-import-standby` environment
wait timer to the minutes remaining until 10:27 UTC that Saturday. Then run
**SEC filing checks** on `main` with `backup_date` set to the verification date.
Leave the billing-only option off. Check that the run is waiting on GitHub.
Cancel that run to withdraw the backup.

The timer releases the backup independently of the 09:27 schedule. Only one
job at a time can check the import budget and write filings. A completed
check or a confirmed budget pause makes the second job skip Neon. If billing
was unavailable, the backup checks it again. The same Saturday, month and
spending rules apply. The database checkpoint prevents a second batch for
the same week.

The `filing-import-verification` environment uses a 255-minute
[wait timer](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#wait-timer).
GitHub waits without holding a runner. The job reads
[hourly usage](https://neon.com/docs/guides/consumption-metrics) before it opens
PostgreSQL. Those hours include other project traffic. The estimate uses
[Launch rates](https://neon.com/docs/introduction/plans) for compute and 31 days
of added storage. The monthly forecast includes the full Saturday reserve.

The job checks every new filing against the import record in a read-only
transaction, even if billing data is late. It tests one new 10-K and one
10-Q when available, with up to four requests to Search and Screen. These
requests can incur normal query costs. The job has no Voyage key and cannot
index filings. A missing match or incomplete usage report fails verification.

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
