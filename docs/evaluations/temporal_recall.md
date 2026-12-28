# Which companies disappear from a filing screen?

“Which companies disclose cybersecurity incident response?” returned two
issuers in a local screen of 10-Qs as of August 31, 2025. Exact
retrieval returned ten. FDRE had ranked all passages, kept 150 and then
discarded 146 outside the selected filings. Ranking within the filings
first recovered all ten issuers.

This measures agreement with an exact ranking. A match alone does not
establish that a company made a particular disclosure.

## Screen results

We replayed 18 themes against four filing windows. For each theme we
compared the issuers shown by FDRE with those represented in the exact
top 50, subject to the same 25-issuer display limit. Each issuer counts
once per screen and can recur across themes.

| Cutoff (end of day UTC) | Forms | Eligible issuers | Before | After | Exact |
| --- | --- | ---: | ---: | ---: | ---: |
| 2025-02-10 | 10-K | 10 | 152 | 169 | 169 |
| 2025-03-31 | Both | 30 | 331 | 331 | 331 |
| 2025-08-31 | 10-Q | 13 | 123 | 176 | 176 |
| 2025-08-31 | Both | 34 | 326 | 326 | 326 |
| **72 screens** | | | **932** | **1,002** | **1,002** |

The old query dropped issuers on 24 screens. The new query matched every
issuer set in six runs. Median screen time rose from 58 to 82 ms and p95
from 109 to 152 ms. We alternated run order on one local PostgreSQL 16
database with pgvector 0.8.2, cached query vectors, no reranker and no audit
writes. Large filing lists cost more to rank. These are local timings.

Three development questions had reviewed passages in these filings. When
we specified just the filing accession at its release time, the NVIDIA
revenue table (`development-94d18f20e113`) moved from missing to rank 47.
The AbbVie evidence stayed at rank one. The Home Depot evidence stayed
outside the top 50, even in exact search.

## What changed

[Dense retrieval](../../src/fdre/retrieval/dense.py) now ranks explicit
accessions exactly and fetches passage text after choosing IDs. For broad
date searches, eligibility precedes the limit. Ordering by distance alone
keeps the HNSW index available. A final sort uses distance and chunk ID.

On the same 63,943 passages, 98 prompts at nine cutoffs recovered 43,969
of 44,100 exact candidates (99.7%), up from 33,309 (75.5%). All 882 lists
filled, but 83 missed at least one exact neighbor. Approximate search can
still run out of candidates on selective filters. A full exact scan on
every query risks [timeouts](screen_scan_timeout_2026-09-24.md).

For dated searches requesting fewer than 50 candidates, FDRE keeps the
same internal limit of 150 eligible IDs. In a paired run at limits 5 and
20, this made all 1,764 shorter lists match the corresponding prefix of
the 50-result search. The caller’s output limit stays unchanged.

The 98 prompts combine the 18 screen themes with 80 development questions
sent directly to dense retrieval. Cutoffs were midnight UTC on December 1,
2024 and January 30, February 10, 15 and 22, March 1, June 1, August 1 and
September 1, 2025. No production queries or embeddings were used.

## Reproduce

Use Python 3.12, Rust 1.89+ and a local [PostgreSQL test database](../../CONTRIBUTING.md#develop-with-postgresql).
From the FDRE root, install the optional study tools in a separate environment.
The commands below use a Linux CPU wheel.

```sh
git clone https://github.com/kenchengkc/temporal-correctness ../revision-index
ri=$(realpath ../revision-index)
git -C "$ri" checkout 1ecbcf0b792f5c31d08f384afb2c3a6d6c6f549d
UV_PROJECT_ENVIRONMENT=../fdre-replay-env uv sync --frozen --python 3.12
. ../fdre-replay-env/bin/activate
uv pip install --index https://download.pytorch.org/whl/cpu 'torch==2.8.0+cpu'
uv pip install -r "$ri/examples/sklearn_history/requirements.txt" "$ri"
export FDRE_POSTGRES_TEST_URL=postgresql+psycopg://fdre:fdre@127.0.0.1:15432/fdre
DATABASE_URL="$FDRE_POSTGRES_TEST_URL" alembic upgrade head
export PYTHONPATH="$PWD:$PWD/src:$ri"
python -m scripts.benchmarks.benchmark_temporal_recall --cache ../replay-cache
```

The quick check uses 538 public excerpts, 80 development prompts and a
50-candidate limit. At seven January 1 cutoffs (2020–26), the first five
positions recovered 2,800/2,800 exact IDs, up from 2,410. Restricting the
2022, 2024 and 2026 runs to the latest 20 eligible accessions recovered
1,200/1,200, up from 1,115.

For the 72 screens, check out the [EdgarTools](https://github.com/dgunning/edgartools)
fixtures. Encoding the full filings can take about an hour on CPU.

```sh
git clone --filter=blob:none --sparse https://github.com/dgunning/edgartools ../edgartools
git -C ../edgartools -c core.autocrlf=false checkout fae502bcbdf8d729dc8fa99dafc65c7484afd6bd
git -C ../edgartools -c core.autocrlf=false sparse-checkout set tests/fixtures/html
python -m scripts.benchmarks.benchmark_filing_screens \
  --html ../edgartools/tests/fixtures/html --cache ../replay-cache
```

FDRE matches fixture ticker and SHA-256 against its HU-5 snapshot, then
parses and chunks 47 filings. The themes come from the five cross-sectional
latency queries and 13 distinct development prompts without conditions.
Each screen uses the latest eligible filing per issuer.

Both scripts use temporary tables and local MiniLM vectors padded with zeros
to exercise the 512-dimensional half-precision path. [Revision Index](https://github.com/kenchengkc/temporal-correctness)
ranks normalized copies of the same stored vectors. Its higher-precision
scores can break near ties differently from pgvector.

For the baseline, keep these scripts and rerun the Python commands with
the original retrieval module first on the import path.

```sh
git worktree add --detach ../fdre-before 8da78fa8adae9c76a061b54634da9224d32fa25a
export PYTHONPATH="../fdre-before/src:$PWD:$ri"
```
