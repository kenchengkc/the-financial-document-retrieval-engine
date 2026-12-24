# Financial Document Retrieval Engine

FDRE searches the annual and quarterly reports (10-Ks and 10-Qs) that companies file
with the SEC. Ask a question, check the cited passages, or compare what a company
said in two filings.

[Open the research panel](https://thefdre.com) · [Try the filing lab](https://thefdre.com/lab) · [Run locally](#run-the-local-demo) · [Architecture](#architecture) · [Research results](#research-results)

## Using the research panel

To find companies discussing new data centers, open **Screen** and enter
`data center construction`. Pick a company, then use its ticker in **Retrieve** to
compare the latest filing with an earlier one.

| Tab | What you can do |
| --- | --- |
| **Ask** | Ask a question and check the cited passages. If the evidence is too weak, Ask explains why it can't answer. |
| **Retrieve** | Search filing text, compare reports, look up financial figures, or export data as CSV, JSON, or Parquet. |
| **Screen** | Search for a topic across companies and read the results grouped by company. |
| **Signals** | Inspect a saved study of stock returns after filings, including the data and assumptions behind it. |

A March quarterly report filed in May won't appear in an April search. In
**Retrieve → Search text**, the **As-of date** sets the cutoff at the start of the
selected day in UTC. For an exact time, send `filters.as_of` with a UTC offset to
`POST /search`.

For a historical S&P 500 study, check which companies belonged to the index at the
time. FDRE tracks membership and ticker changes by date. [Historical membership guide](docs/research/historical_universe.md)

## Run the local demo

Use Python 3.11 or later, uv 0.12.10, and Node.js 22. The demo loads one
[fictional 10-K](data/sample/sec_filing.html) into a temporary SQLite database.
It runs without Docker, API keys, or SEC downloads.

From the root of a fresh checkout, start the API. The `vercel-demo` setting tells
the API to create the tables and load the sample at startup.

```bash
APP_ENV=vercel-demo DATABASE_URL="sqlite:///$(mktemp)" \
  uv run --frozen uvicorn apps.api.app.main:app
```

In a second terminal, start the web app from the same checkout.

```bash
cd apps/web
cp -n .env.example .env.local
npm ci
npm run dev
```

Open the [local research panel](http://localhost:3000) and choose **Retrieve → Search text**.
Enter `EXMPL` under **Tickers** and search for `subscription demand`. Leave **As-of date**
blank because the sample has no SEC acceptance time. The first result should read
“Revenue increased because subscription demand grew.”

You can run the same search in the [API docs](http://localhost:8000/docs) or with curl.

```bash
curl -s http://localhost:8000/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"subscription demand","filters":{"tickers":["EXMPL"]},"top_k":1}'
```

The demo matches words using a local hash function. Production search also finds
passages that express the same idea in different words.

### Develop with PostgreSQL

For database or search work, stop the demo API and run these commands from the
repository root. Docker Compose starts PostgreSQL with the pgvector extension.
The example settings use local embeddings.

```bash
cp -n .env.example .env
uv sync --frozen --extra dev --extra data
docker compose up -d --wait postgres
uv run alembic upgrade head
uv run python -m scripts.pipelines.retrieval_pipeline seed-demo
uv run uvicorn apps.api.app.main:app --reload
```

Before downloading real filings, set `SEC_USER_AGENT` in `.env` to your name and
contact email. Run `uv run python -m scripts.pipelines.retrieval_pipeline --help`
to see the import, indexing, and export commands.

## Architecture

The importer runs separately from the API. They share one PostgreSQL database, so a
search can return a passage, its filing date, and its source without contacting the SEC.

```mermaid
flowchart LR
    sec["SEC filings and Company Facts"] --> jobs["Python importer on GitHub Actions"]
    jobs -->|filings, facts and vectors| db[("PostgreSQL with pgvector on Neon")]
    jobs -->|passages on approved runs| voyage["Voyage"]
    web["Next.js on Vercel"] -->|requests| api["FastAPI on Railway"]
    api -->|reads evidence and records results| db
    api -->|search queries| voyage
```

### How filings are stored

The importer records each filing's SEC accession number, company, and availability
time in `documents`. It uses the SEC acceptance time when available and midnight UTC
on the filing date otherwise. A search with a cutoff requires `available_at <= as_of`.

The parser stores headings, paragraphs, and tables in reading order in
`document_elements`. It splits long text into searchable passages in `chunks`.
Each passage points back to its source element and filing. A separate table,
`financial_facts`, stores reported figures from SEC Company Facts with the unit,
period, and accession number. [Database models](apps/api/app/models/)

### How the vector index works

Voyage's `voyage-4-large` model represents a passage as 512 numbers, called an
*embedding*. The `embeddings` table stores the vector with its passage ID, provider,
model, and dimensions. PostgreSQL's `halfvec` uses two bytes per number, about 1 KiB
per passage before row and index overhead.

In a [recorded production snapshot](docs/evaluations/eval_results.md#current-production-snapshot),
3,204 filings produced 3,039,403 passages. Switching to half precision
[reduced database storage](docs/evaluations/eval_results.md#storage-and-cached-answer-measurements)
from about 15 GB to 11 GB.

PostgreSQL uses two [search indexes](apps/api/alembic/versions/c2d4e6f8a101_add_retrieval_indexes.py).

- **GIN** maps words to passages for keyword search.
- **HNSW** links similar vectors for the same Voyage model and dimensions. The search
  follows those links using cosine distance, a measure of how closely two vectors
  point in the same direction. It can find “buying machinery” for a query about
  “equipment spending.” Visiting only part of the index saves time but can miss a match.

Paid document indexing is off by default. Each paid run needs explicit approval and a
configured token price. Imports reuse matching embeddings. Searching the existing index
can still incur query or reranking charges. [Cost policy](docs/operations/cost_budget.md)

### What happens on a request

- **Search** (`POST /search`) combines keyword and vector scores when you supply a
  ticker or the API identifies a company in the query. Without a ticker, production search
  first selects nearby passage IDs by vector, then joins them to filings and applies
  filters. A narrow filter can leave fewer results than requested.
  [Ranking](src/fdre/retrieval/hybrid.py) · [Vector queries](src/fdre/retrieval/dense.py)
- **Ask** (`POST /answer`) selects filing text, tables, or reported figures. It checks
  that each claim cites evidence and that quoted words match the source. Only
  verified answers can enter the cache. [Answer workflow](src/fdre/answering/workflow.py)
- **Screen** (`POST /research/thematic-scan`) groups ranked passages by company
  and limits how many each company can contribute.
  [Research routes](apps/api/app/routes/research.py)

Each API process reuses a pool of database connections, limits concurrent expensive
requests, and sets a time limit on SQL statements. Railway applies database migrations
before starting the API. On Railway, the API checks the database once before accepting
traffic. Recurring `/health` checks leave Neon free to sleep between requests.
Use `/ready` for an on-demand database check.
[Runtime limits](docs/operations/runtime_limits.md) · [Deployment settings](railway.toml) · [System design](docs/architecture/system.md)

## Research results

### Can a filing prove a deal had closed by a given date?

In the [filing lab](https://thefdre.com/lab), ask whether Microsoft had acquired
Activision Blizzard by October 13, 2023. Move the evidence cutoff back one second
to hide the filing, or replace the closing notice with a plan. The lab uses
[saved results](docs/evaluations/temporal_entailment.md), so you can try it
without running a model.

The [research reader](src/fdre/research/temporal_entailment.py) checks who bought
what. A [local DeBERTa model](docs/evaluations/local_nli.md) reads the passage with
the date hidden and judges whether it supports a completed acquisition. Python
checks when the filing became available and compares the closing date with the
deadline. This experiment runs separately from live search.

In one test, Alverbrook bought a canning line from Fenmere. The previous reader
concluded that Alverbrook bought Fenmere. The revised reader identifies Fenmere
as the seller and withholds the answer.

We froze the code before testing 48 new fictional sentence pairs and filings from
32 new buyers. Each pair describes a purchase, then changes one detail so the
second sentence no longer supports the same conclusion. For each real buyer, we
asked about the day before closing and the closing day.

| Measure | Previous reader | Revised reader |
| --- | ---: | ---: |
| Unsupported purchases confirmed | 6/48 | 2/48 |
| Supported purchases recognized | 35/48 | 35/48 |
| Pairs with both answers correct | 30/48 | 34/48 |
| Real buyers with both dates correct | 30/32 | 30/32 |

Only four pairs changed, too few for a firm conclusion (p = 0.125). Both readers
still mistook a sawmill purchase for a takeover and used a later payment date as
the closing date. Across 448 filing trials, all answers, dates, and citations
matched. Neither reader answered before disclosure or reversed a yes when the
closing moved earlier.

[Inspect the comparison](https://thefdre.com/lab#acquisition-transactions) · [Read the protocol and reproduce the results](docs/evaluations/acquisition_transactions.md)

Earlier studies cover [date comparisons](docs/evaluations/hybrid_nli.md),
[grammar](docs/evaluations/acquisition_grammar.md), [buyers and sellers](docs/evaluations/acquisition_direction.md),
[payment recipients](docs/evaluations/acquisition_payments.md), [ownership transfers](docs/evaluations/acquisition_ownership.md),
and [asset purchases](docs/evaluations/acquisition_scope.md).

### How often does search find the evidence?

On a [published test of 40 questions](docs/evaluations/eval_results.md#retrieval-benchmark),
the first ten results contained an average of 37.5% of the passages reviewers marked
as relevant. The target is 85%. The acquisition experiment above starts with
selected passages, so its scores measure a different task.

### Do changes in risk disclosures predict stock returns?

The [study](docs/evaluations/eval_results.md#current-interpretation) remains
inconclusive. The original analysis could not reliably identify which share class
to use. The revised analysis lacked enough later price data to measure returns
over every planned interval.

## Working with the code

The [contributor guide](CONTRIBUTING.md) covers setup, tests, and data rules.
The [documentation index](docs/README.md) lists research guides and operating
procedures. To check a saved study without a database connection, follow the
[experiment guide](docs/research/experiment-bundles.md).
