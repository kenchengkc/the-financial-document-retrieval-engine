# Can a filing support the calculation?

Open [/lab/ratios](http://localhost:3000/lab/ratios) in the local web app.
Chevron reports a current ratio of 1.1. Its balance sheet gives
40,911 ÷ 38,558 = 1.06 to two decimal places. Switch to the summary
to compare the two, or step back one second to hide the filing.

## First results

Each case specifies a filing, metric and cutoff. A correct answer needs both
signed dollar amounts, their source cells, the right period and the correctly
rounded value. The baseline takes the first matching consolidated USD tags
at period end. Both methods use the same source parser.

| Sample | First pair correct | Checked answer correct | Correct refusals | Early refusals |
| --- | ---: | ---: | ---: | ---: |
| Development, 20 reports | 31/32 | 32/32 | 3/3 | 35/35 |
| Six new annual reports | 10/11 | 9/11 | 1/1 | 12/12 |
| Ten new quarterly reports | 14/14 | 14/14 | 4/6 | 20/20 |
| Final 15 quarterly reports | 27/28 | 27/28 | 2/2 | 30/30 |

The selectors tied on the final sample. Searching by input names did improve
table coverage. BM25 found both cells in the first five tables in **24/28**
cases, up from **15/28** with metric names. Ten improved and one regressed.
This measures table search within a known filing. It cannot establish a
gain in deployed hybrid retrieval.

## What changed

- **Period.** Boeing reports six-month profit before a quarterly loss.
  The June 2025 quarter uses −176 ÷ 22,749, giving −0.77%.
- **Revenue.** The first annual run declined Cheniere and Viper because
  customer revenue and total revenue differed. Use the broader reported
  total beside operating income. The [FASB examples](https://xbrl.fasb.org/impguidance/Rev2_TIG/revenue_2.pdf)
  show why the two concepts differ.
- **Scope.** Both methods answered two unsupported quarterly questions.
  Disney and Honeywell tag segment profit without dimensions. Require
  operating income and revenue in the same table and context as net
  income or income tax. Reject explicit segment and adjusted labels.
  This can miss valid split income statements.
- **Tax basis.** Both selectors missed Kraft Heinz's sales including
  assessed tax. Accept that reported basis and reject conflicting figures.

After these changes, replay gives 85/85 checked answers against 83/85
first pairs, 12/12 correct refusals against 10/12, and 97/97 early refusals.
All cases are now regression tests. A separate model read the statements
and checked the tags without seeing predictions. There was no human review.

## Reproduce

Set `SEC_USER_AGENT` to your application and contact. The first command
caches the primary documents. The second uses an offline fixture directory.

```sh
SEC_RATE_LIMIT_REQUESTS_PER_SECOND=1 uv run --frozen python -m scripts.benchmarks.filing_ratios --sec
uv run --frozen python -m scripts.benchmarks.filing_ratios --html /path/to/html --split development
```

The [manifest](../../data/evals/filing_ratios.csv) pins the static bytes.
The benchmark strips only a changing, empty SEC script at the end of the
body if needed to match that hash. Ingestion hashes the original bytes.
Apply each sign and scale before dividing. A vertical
bar separates equivalent fact IDs. Table coverage accepts both cells across
five outer tables or a reviewed alternative. Alternatives are incomplete.

The development reports were chosen for difficult layouts. The annual set
takes all 2026-dated 10-K and 10-Q HTML files up to 10 MB in the
[pinned fixture directory](https://github.com/dgunning/edgartools/tree/fae502bcbdf8d729dc8fa99dafc65c7484afd6bd/tests/fixtures/html).
Both quarterly samples use original fiscal Q2 filings ending in 2026.
Issuer lists were fixed before each run. The last 20-name list excluded
CAT, NKE, PFE, C and GS for prior exposure. No replacements.

## API

New imports index the cells during parsing. To index an existing
original with retained HTML and parse provenance, run the first command.
It leaves passages and embeddings intact. The request assumes the June 2025
Boeing report is indexed. Use a retained accession in your database.

```sh
uv run python -m scripts.ingestion.download_filings --reindex-ratios --tickers BA --forms 10-Q --limit 1
curl -G http://localhost:8000/research/ratio \
  --data-urlencode accession_number=0000012927-25-000062 \
  --data-urlencode metric=operating_margin \
  --data-urlencode as_of=2025-08-15T00:00:00Z
```

Use `current_ratio` for current assets divided by current liabilities.
`operating_margin` gives a percent for a single quarter (80–100 days) or
year (350–375 days). Only original reports with supported inline XBRL
qualify. Follow each `source_url#fact_id` to inspect a cell. An unavailable
report yields no calculations or future source details. The cutoff must
reach both acceptance and recorded availability. The replay uses acceptance
as a proxy. [Public dissemination can be later](https://www.sec.gov/submit-filings/filer-support-resources/how-do-i-guides/determine-status-my-filing).
