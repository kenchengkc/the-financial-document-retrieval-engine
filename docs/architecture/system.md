# Architecture

The importer and API use the same PostgreSQL database for text search, vectors,
filing metadata, reported figures and research records. Ingestion runs outside the
request path. Opening a stored passage requires no SEC request.

```mermaid
flowchart LR
    sec["SEC filings and Company Facts"] --> jobs["Python importer on GitHub Actions"]
    jobs -->|filings, facts and vectors| db[("PostgreSQL with pgvector on Neon")]
    jobs -->|passages on approved runs| voyage["Voyage"]
    web["Next.js on Vercel"] -->|requests| api["FastAPI on Railway"]
    api -->|reads evidence and records results| db
    api -->|search queries| voyage
```

## System boundaries

### SEC ingestion

- Cached, rate-limited SEC client with descriptive user-agent enforcement.
- Idempotent metadata upserts keyed by company and accession.
- SEC acceptance timestamps promoted to indexed `accepted_at` / `available_at` fields.
- Amendment status and original-accession lineage stored explicitly.
- SHA-256 source identity and deterministic CIK/accession storage paths.
- Bounded annual/quarterly depth controls for production ingestion.

### Parsing and indexing

- HTML parser emits ordered text, section-header, title, and table elements.
- Text chunks never cross source-element boundaries.
- Tables retain Markdown plus compact summaries.
- Embeddings are incremental and resumable.
- PostgreSQL uses generated `tsvector` GIN indexes for lexical retrieval.
- The [partial HNSW index](../../apps/api/alembic/versions/c2d4e6f8a101_add_retrieval_indexes.py)
  uses cosine distance for 512-dimensional Voyage embeddings. Each `halfvec` uses about
  1 KiB before row and index overhead. [Storage and search measurements](../evaluations/eval_results.md#storage-and-cached-answer-measurements)
- Metadata indexes cover company, form, period, availability, section, and embedding model.

### Retrieval and answer workflow

- Exact ticker boundaries and normalized company aliases avoid substring inference.
- Broad thematic questions do not infer accidental ticker filters.
- With a ticker, search filters passages in SQL and combines normalized keyword and vector scores by default.
- Without a ticker, search uses vector scores alone. The broad Voyage search gets candidate IDs from the HNSW index first, then joins them to filings, applies filters, and ranks the remaining passages.
- [`POST /answer`](../../src/fdre/answering/workflow.py) ranks text, tables and financial
  facts, checks citations for each claim and verifies quotations against source text.
- [`POST /research/thematic-scan`](../../apps/api/app/routes/research.py) groups ranked
  passages by company and caps each company's contribution.
- Evidence gates abstain for weak support, private information, unsupported forecasts, missing facts, or invalid citations.
- Point-in-time-aware answer caching never caches abstentions.

### Research interfaces

- Filing differences use deterministic comparable periods and classify added/removed/changed passages.
- Company Facts preserve raw facts and map restrained canonical metrics.
- New research panels use `fdre-panel-v4`. A 10-Q comparison needs an earlier filing already public at the decision time, with a period end within seven days of the year-ago target. Stored v3 panels replay their original selection rule.
- Every computed feature carries deterministic lineage with calculation version, parameters, exact source accessions, per-source availability timestamps, corpus snapshot identity, and SHA-256 lineage ID.
- Cross-sectional screens evaluate structured conditions before optional semantic retrieval and constrain evidence to exact PIT-selected accessions.
- Signal studies consume provider-neutral adjusted bars and retain selected feature lineage in events and experiment identity.
- Panel, screen, and signal lineage can be verified after export or replay.

See [`feature_lineage.md`](feature_lineage.md) for the stable lineage contract.

## Historical Universe v1

The [database models](../../apps/api/app/models/) separate an SEC issuer from its
listed securities. For example, two share classes can have the same CIK and different
tickers. An issuer can have many securities. Each security has two independent histories.

| Table | What must be true at the cutoff |
| --- | --- |
| `security_identity_periods` | The symbol, name and exchange identify the security on that date. |
| `universe_memberships` | The security belongs to the requested index on that date. |

All historical identity and membership intervals use half-open `[effective_from, effective_to)` semantics. Strict snapshots fail closed on overlapping intervals, missing active identity, rejected evidence, or unresolved provisional membership.

See the [historical membership guide](../research/historical_universe.md) for the full design.

## Point-in-Time model

The [SEC importer](../../scripts/ingestion/ingest_sec_sample.py) sets `available_at`
to the acceptance timestamp. If only a filing date is available, it uses midnight
UTC on that date. This fallback cannot establish intraday timing. A search with
a cutoff requires

```text
document.available_at <= as_of
```

Panel generation requires every source document/fact used by a row to be available no later than the row timestamp. Every structured feature records its own `max_source_available_at`; lineage verification rejects future sources, incomplete timestamps, inconsistent availability ceilings, or hash mismatches.

Historical-universe snapshots add a second independent PIT condition:

```text
membership_effective_from <= as_of < membership_effective_to
```

with the corresponding security identity also valid at `as_of`.

Amendments compare to their original accession. Non-amended 10-K filings compare with the prior annual filing; 10-Q filings prefer the same quarter one year earlier.

## Reproducibility model

FDRE distinguishes deterministic structured lineage from provider-dependent semantic output.

- Feature lineage IDs fingerprint structured calculation/source identity.
- Universe snapshot IDs fingerprint exact membership/identity provenance.
- Screen lineage digests fingerprint the structured inputs evaluated across the PIT universe.
- Complete signal studies include selected accession/lineage identity in experiment keys and immutable manifests.
- Frozen benchmark datasets and first-run holdout artifacts are hash-pinned rather than overwritten.

Provider/reranker output is intentionally not misrepresented as deterministic structured lineage.

## Operations and failure behavior

- Batch ingest creates manifests with configuration, stage status/latency, before/after counts, provider usage, estimated cost, failures, and completion state.
- Quality audits report stale companies, missing forms, duplicate accessions, documents without chunks, chunks without embeddings, facts without documents, freshness, and coverage.
- [Railway](../../railway.toml) runs `alembic upgrade head` before starting the API.
  The [startup check](../../apps/api/app/main.py) queries PostgreSQL once. Recurring
  [`/health` checks](../../apps/api/app/routes/health.py) let Neon sleep between
  requests. Use `/ready` to check the database on demand.
- Each API process limits concurrent work and sets a timeout on interactive SQL.
  See [runtime limits](../operations/runtime_limits.md) for overload behavior.
- Ingestion and study jobs check the database revision with `alembic current --check-heads` before using it. If the revisions differ, check the Railway deployment and rerun the job from the matching commit.
- Market-data workflows use cache-first behavior, bounded provider retries/fallbacks, and fail-fast circuit breaking under rate limiting.
- Research outcomes may validly be `PROMOTE`, `REJECT`, or `INSUFFICIENT`; workflow success is not equated with statistical success.

## Cost model

FDRE keeps recurring infrastructure intentionally small:

- PostgreSQL replaces separate vector, lexical, trace, fact, cache, and experiment services while current SLOs remain achievable.
- SEC responses and market outcomes are cached.
- Embeddings are missing-only, batched, rate-limited, and retryable.
- Older research history should favor structured features/lineage and Parquet artifacts rather than bulk historical embeddings.
- Redis, Kafka, Elasticsearch/OpenSearch, Snowflake, distributed queues, and a separate feature store remain deferred until measured workload thresholds justify them.
- Historical bulk/cold artifacts may use cheap object storage only when storage growth warrants it.

The [operating cost policy](../operations/cost_budget.md) sets the monthly target and limit.

## Structural constraints

- The [current S&P 500 snapshot](../../src/fdre/research/historical_universe/current_snapshot.py)
  supports catalog reconciliation and present-day identity seeding. Historical analyses
  need separate dated evidence to avoid survivorship bias.
- Public historical-index evidence can be incomplete or contradictory; FDRE must preserve provenance and ambiguity instead of silently inventing dates.
- The interactive vector corpus is intentionally bounded; long research history does not imply embedding every historical paragraph.
- PDF parsing remains optional; the production corpus is SEC filing HTML.
- 8-K ingestion remains gated on explicit PIT research/evaluation value.
- Semantic provider output is not deterministic research lineage.

See the [evaluation results](../evaluations/eval_results.md) for search quality, latency, corpus size, and study results.
