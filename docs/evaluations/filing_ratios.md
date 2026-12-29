# Can a filing support the calculation?

Open [/lab/ratios](http://localhost:3000/lab/ratios) in the local web app.
Chevron reports a current ratio of 1.1. Its balance sheet gives
40,911 ÷ 38,558 = 1.06 to two decimal places. Switch to the summary
to compare the two, or step back one second to hide the filing.

## First results on each sample

Each question specifies a filing, metric and cutoff. A correct answer needs
both signed dollar amounts, source cells, the right period and a correctly
rounded value. The baseline takes the first matching consolidated USD tags
at period end. Both methods use the same parser within each run.

| Sample | First pair correct | Checked answer correct | Correct refusals | Early refusals |
| --- | ---: | ---: | ---: | ---: |
| Development, 20 reports | 31/32 | 32/32 | 3/3 | 35/35 |
| Six annual reports | 10/11 | 9/11 | 1/1 | 12/12 |
| First ten Q2 reports | 14/14 | 14/14 | 4/6 | 20/20 |
| Next 15 Q2 reports | 27/28 | 27/28 | 2/2 | 30/30 |
| 17 Q3 reports | 26/27 | 25/27 | 7/7 | 34/34 |
| Eight new Q3 utilities | 16/16 | 15/16 | — | 16/16 |

The checked selector lost to the baseline on both Q3 samples. It refused
three valid questions. The utilities sample had no unsupported questions.
A separate model checked the statements against the tags without seeing
predictions. The labels have no human review.

Searching for input names instead of metric names helped BM25 find both
cells in the first five tables. Coverage rose from **15/28 to 24/28** in
the second Q2 sample and **16/27 to 20/27** in Q3. On the eight utilities,
both queries scored **5/16**, with one win and one loss. This tests table
search within a known filing. It cannot establish a gain in deployed
hybrid retrieval.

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
- **Utilities.** Duke Energy reports $9,104 million of operating revenue
  and $9,101 million from customer contracts. Southern Company also
  reports separate totals. Select the full operating revenue beside
  operating income, including regulated and unregulated revenue.
  On eight other utilities this raised correct answers from 13/16 to
  15/16. Both versions ran before labeling.
- **Precision.** Eversource reports $629,737 thousand of operating income
  on its [statement](https://www.sec.gov/Archives/edgar/data/72741/000162828026071541/es-20260930.htm#f-205)
  and $629.7 million in a note. Use the finest reported facts only when
  the concept and context match, all [rounding intervals](https://www.xbrl.org/Specification/oim/REC-2021-10-13/oim-REC-2021-10-13.html#sec-consistent-duplicates)
  overlap and equal precisions agree. The chosen pair must still appear
  together for operating margin.

The resulting **regression replay** covers 76 filings. Both the baseline
and the checked selector now recognize more revenue tags. The checked
selector gives 128/128 answers and 19/19 correct refusals against
126/128 and 17/19 for first pairs. All 147 early requests are refused.
The rounding change has only been tested on known cases and fixtures.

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
The quarterly samples use original 2026 10-Qs. Issuer lists were fixed
before each run, without replacements. The second Q2 list excluded CAT,
NKE, PFE, C and GS for prior exposure. Q3 excluded CRM for prior exposure
and QCOM and MU because their fiscal Q3 ended outside August–October.
The last eight issuers specifically test utility revenue. Seven of those
filings cover multiple registrants. Use the consolidated parent.

To check the Q3 results above, keep the current CSV and benchmark script.
Run the [pre-fix parser and selector](https://github.com/kenchengkc/the-financial-document-retrieval-engine/commit/9b9a3a30fc568f602cc7129f39e78a4b2bc03f14)
on `--split q3` and `--split utilities`. Then compare the
[revenue change](https://github.com/kenchengkc/the-financial-document-retrieval-engine/commit/874143a71752b694cc73121b1ec85c56a348141d)
on the same utilities.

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
