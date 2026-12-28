# Financial Document Retrieval Engine

FDRE searches SEC filings as of a given time. A March 10-Q filed in May stays out
of an April search. You can compare filings, trace an answer to the original
passage, or reconstruct which securities belonged to the S&P 500 on a past date.

[Research panel](https://thefdre.com) · [Filing lab](https://thefdre.com/lab) · [Local demo](#run-the-local-demo) · [Architecture](#architecture) · [Research results](#research-results)

The [September 2026 snapshot](docs/evaluations/eval_results.md#current-production-snapshot)
indexed **3,039,403 passages from 3,204 filings**. Storing 512-dimensional vectors
in pgvector's `halfvec` reduced the database from **about 15 GB to 11 GB**.
In the [filtered search benchmark](docs/evaluations/eval_results.md#exact-versus-ann),
the approximate index returned the same top ten as exact search.

## Architecture

The Python importer and FastAPI share one PostgreSQL database. The Next.js
client can retrieve a passage, its filing and its source without a live SEC request.

- [Search](src/fdre/retrieval/hybrid.py) combines keyword and vector scores for
  ticker queries. Broader searches [fetch vector candidates](src/fdre/retrieval/dense.py)
  before filtering, so narrow filters can return fewer than `top_k` passages.
- [Answers](src/fdre/answering/workflow.py) require citations to retrieved text,
  tables or reported figures. The API abstains when support is insufficient and
  caches only verified answers.
- [Historical screens](docs/research/historical_universe.md) check membership
  and security identity separately. Two share classes can belong to one SEC
  issuer, and the same ticker can refer to different companies over time.

[System design and deployment](docs/architecture/system.md) · [Feature lineage](docs/architecture/feature_lineage.md) · [Cost controls](docs/operations/cost_budget.md)

## Research results

| Question | Result |
| --- | --- |
| [Can a filing support the calculation?](docs/evaluations/filing_ratios.md) | On the last 15 filings, both selectors found 27/28 input pairs. Searching for the input names raised top-five table coverage from 15/28 to **24/28**. |
| [How much relevant evidence appears in the first ten results?](docs/evaluations/eval_results.md#retrieval-benchmark) | On 40 published questions, hybrid Recall@10 was **37.5%**, versus 35% for vectors and 25% for keywords. The target is 85%. |
| [Can a reader distinguish buying a company from buying its assets?](docs/evaluations/acquisition_transactions.md) | On 48 fictional pairs, false confirmations fell from 6 to 2. Both readers recognized 35 supported purchases. Four changed decisions were inconclusive (p = 0.125). |
| [Do changes in risk disclosures predict returns?](docs/evaluations/eval_results.md#current-interpretation) | **Insufficient data.** The first study stopped on ambiguous share classes. The amended run lacked three benchmark return windows. Neither run scored returns. |

Try [financial ratios](http://localhost:3000/lab/ratios) in the local web app.
Check the figures behind Chevron’s reported ratio, then move the cutoff to
one second before SEC acceptance.

The [filing lab](https://thefdre.com/lab) replays the acquisition experiment on
selected passages. [DeBERTa](docs/evaluations/hybrid_nli.md) reads the text with
dates hidden. [Python](src/fdre/research/temporal_entailment.py) checks the
closing date and filing time. Move the cutoff back one second to hide the
filing that confirmed Microsoft's purchase of Activision Blizzard.

## Run the local demo

From a fresh checkout with Python 3.11+ and uv 0.12.10, start the API.
It loads a [fictional 10-K](data/sample/sec_filing.html) into temporary SQLite
and uses local hash embeddings. No Docker, API keys or SEC downloads are needed.

```bash
APP_ENV=vercel-demo DATABASE_URL="sqlite:///$(mktemp)" \
  uv run --frozen uvicorn apps.api.app.main:app
```

In another terminal, try the [API](http://localhost:8000/docs).

```bash
curl -s http://localhost:8000/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"subscription demand","filters":{"tickers":["EXMPL"]},"top_k":1}'
```

The first result should contain “Revenue increased because subscription demand grew.”

To use the [web app](http://localhost:3000), start it with Node.js 22.

```bash
cd apps/web
cp -n .env.example .env.local
npm ci
npm run dev
```

Under **Retrieve → Search text**, use the same ticker and query. Leave **As-of date**
blank because the sample has no availability timestamp. For real filings, this
field sets midnight UTC at the start of the day. Send `filters.as_of` with a
UTC offset to `POST /search` for finer control.

[PostgreSQL setup](CONTRIBUTING.md#develop-with-postgresql) · [Tests](CONTRIBUTING.md#verification) · [Research and operations guides](docs/README.md)
