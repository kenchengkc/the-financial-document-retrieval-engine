# Financial Document Retrieval Engine

FDRE searches SEC filings as of a given time. A March 10-Q filed in May stays out
of an April search. You can compare filings, trace an answer to the original
passage, or reconstruct which securities belonged to the S&P 500 on a past date.

[Website](https://thefdre.com) · [Filing lab](https://thefdre.com/lab) · [Local demo](#run-the-local-demo) · [Architecture](#architecture) · [Research results](#research-results)

[![A quoted answer linked to the sentence it came from in Meta's 10-Q](docs/images/recorded-answer.png)](https://thefdre.com)

Asked about Meta's data center commitments, FDRE retrieved ten passages, kept
eight after reranking and quoted one sentence from
[Meta's 10-Q](https://www.sec.gov/Archives/edgar/data/1326801/000162828025047240/meta-20250930.htm#f-776):

> We also have $81.19 billion of non-cancelable contractual commitments as of September 30, 2025.

The SEC accepted that filing at 22:50 UTC on October 29, 2025. A search as of
00:00 UTC that day leaves it out, and a search as of 00:00 UTC on October 30 can
return it. The [saved example](apps/web/app/home-evidence.json) is
[tested against the date filter](tests/unit/fdre/test_home_evidence.py).

## Coverage

| November 2, 2026 | Count |
| --- | ---: |
| S&P 500 companies | 499 |
| Filings stored | 13,525 |
| Filings with searchable passages | 3,493 |
| Searchable passages | 3,235,689 |

These counts come from the live [coverage](https://api.thefdre.com/coverage) and
[data quality](https://api.thefdre.com/operations/quality) endpoints. The
[research archive](docs/research/archive.md) stores older annual reports without
passages, so text search does not reach them.

FDRE checks the SEC daily for new 10-Ks and 10-Qs. The [weekly import](docs/operations/cost_budget.md#weekly-filing-imports)
runs only in approved months. It pauses if the projected Neon bill exceeds $10
or current billing data is unavailable. Search and Screen still work with
existing filings. New reports can match keywords before a manual update adds
them to semantic search.
[Import benchmarks](docs/evaluations/weekly_filings.md) · [Earlier snapshots](docs/evaluations/eval_results.md#current-production-snapshot)

## Architecture

The Python importer and FastAPI share one PostgreSQL database. The Next.js
client can retrieve a passage, its filing and its source without a live SEC request.

- [Search](src/fdre/retrieval/hybrid.py) combines keyword and vector scores for
  ticker queries. Broader searches also check new reports that have no vectors
  for the requested keywords. Screen only uses evidence from each company’s
  latest eligible filing.
- Vectors use pgvector's `halfvec`, which cut the database from
  [about 15 GB to 11 GB](docs/evaluations/eval_results.md#storage-and-cached-answer-measurements).
  In the [filtered search benchmark](docs/evaluations/eval_results.md#exact-versus-ann),
  the approximate index returned the same top ten as exact search.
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
| [Does the evidence support the answer?](docs/evaluations/claim_support.md) | All 33 checked 7B claims had support in the automated review. Four still missed the question. Fixing reporting dates raised supported, correct answers from 2 to 8 on 16 separate extractive questions. [Review examples](https://kenchengkc.github.io/temporal-correctness/claims.html). |
| [Can a filing support the calculation?](docs/evaluations/filing_ratios.md) | In 17 new Q3 filings the calculation passed 25/27 supported questions and declined all seven unsupported ones. Both misses involved utility revenue. |
| [Did the answer cite the right passage?](docs/evaluations/answer_replay.md) | With MiniLM on 724 filings, matching citations rose from 34 to **154 of 229** answerable development questions. Share counts accounted for 96 of the 120 gains. [Replay four cases offline](https://github.com/kenchengkc/temporal-correctness/blob/main/docs/answers.md#replay-four-filing-questions). |
| [How much relevant evidence appears in the first ten results?](docs/evaluations/eval_results.md#retrieval-benchmark) | On 40 published questions, hybrid Recall@10 was **37.5%**, versus 35% for vectors and 25% for keywords. The target is 85%. |
| [Can a reader distinguish buying a company from buying its assets?](docs/evaluations/acquisition_transactions.md) | On 48 fictional pairs, false confirmations fell from 6 to 2. Both readers recognized 35 supported purchases. Four changed decisions were inconclusive (p = 0.125). |
| [Did matching the right quarters improve return predictions?](docs/evaluations/eval_results.md#quarterly-return-comparison) | **Inconclusive.** Across 279 filings, the correlation between scores and later returns was near zero for both versions. The [full study](docs/evaluations/eval_results.md#current-interpretation) still needs more price history. |
| [Did the wording of new risk disclosures predict returns better than word count?](docs/evaluations/eval_results.md#new-risk-wording-and-later-returns) | **Inconclusive.** Across 61 later filings, the local model did worse overall than word count. Each method did better in one of the two quarters. |
| [Which predicted future volatility better, wording or word count?](docs/evaluations/eval_results.md#new-risk-wording-and-later-volatility) | **Word count** did better in both quarters. On the same 61 filings, rank correlations were 0.37 for word count and 0.03 for the model. Recent stock volatility scored 0.57. |

Try [financial ratios](https://thefdre.com/lab/ratios) in the filing lab. Check
the figures behind Chevron’s reported ratio, then move the cutoff to one second
before SEC acceptance.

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
UTC offset to `POST /search` for finer control. **Ask** has no date field and
reads every indexed filing.

[PostgreSQL setup](CONTRIBUTING.md#develop-with-postgresql) · [Tests](CONTRIBUTING.md#verification) · [Research and operations guides](docs/README.md)
