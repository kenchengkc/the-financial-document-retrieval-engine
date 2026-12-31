# Historical Universe research notes

- [Final identity closure](final-identity-closure.md): the committed 45-action adjudication,
  independent 6,088/6,088 production gates, artifact provenance, and one-shot workflow cleanup.
- [HU-5 flagship rerun — 2026-09-06](flagship-rerun-2026-09-06.md): the first unchanged
  post-closure flagship rerun, frozen as `INSUFFICIENT` because issuer-level filings with multiple
  simultaneously active share classes fail closed before market-outcome scoring.
- [HU-5 multi-class issuer outcome policy v1](multiclass-outcome-policy-v1.md): the predeclared
  issuer-level return aggregation rule frozen before any amended rerun or return evaluation.
- [HU-5 market-provider symbology policy v1](market-symbology-policy-v1.md): the predeclared
  historical-ticker to provider-symbol alias contract, including the fail-closed `KFT` spin-off rule,
  frozen before any further amended return evaluation.
- [HU-5 market symbology preflight — 2026-09-06](market-symbology-preflight-2026-09-06.md):
  production proof that all 271 required historical market symbols resolve through the frozen alias
  layer, with the KFT cutoff passing and no return evaluation.
- [HU-5 amended flagship rerun — 2026-09-06](flagship-amended-rerun-2026-09-06.md): the canonical
  cache-only run after symbology closure, frozen as `INSUFFICIENT` because three recent Alphabet
  event/horizon outcomes are right-censored beyond the 2026-09-04 market-cache endpoint.
- [SGPPRB security-type adjudication](sgpprb-adjudication.md): frozen SEC-backed production replay
  for membership blocker 580, including live topology, fail-closed identity handling, and projected
  HU-5 impact.

## Running the flagship study again

The September study fixed the sample at 250 issuers and 3,996 filing events. Its
[original run](https://github.com/kenchengkc/the-financial-document-retrieval-engine/actions/runs/34055143306)
records each filing, the day it entered the study, and the securities it mapped to that day.
The replay uses that cohort even as new filings arrive.

The packaged filing list comes from the September 7 corpus inventory
(`retrieval-development-pilot-20260907-a/manifest.json`, SHA-256
`291c3d703b03eee74a04c321ebc9515afc28159836581bf5f2af180de665763b`). It includes
all 5,701 filings for those issuers, ordered by their original document IDs. Earlier filings
are needed to measure changes in Risk Factors text. Each row records the original SEC acceptance
time, the time available to the study, and the filing's content hash. All 3,996 event dates match
the original run. Sector labels come from the 250 company records, all last updated before the run.

The timestamp matters when a filing arrives near the market close. For example, the September
inventory places American Express's July 24 filing at 12:00:43 p.m. Eastern. A later database
record put it four hours later, which would have moved the event to the next trading session.
The original time matches the [SEC filing record](https://www.sec.gov/Archives/edgar/data/4962/000000496226000322/0000004962-26-000322-index.htm).

On December 2 we rebuilt the Risk Factors inputs for 4,689 filing pairs. The calculation used
5,096 source filings, including 395 whose original bytes had to be recovered and verified. Each
pair has four counts. They record how many Risk Factors passages appeared, disappeared, or were
present in each filing. The scorer checks each prior filing and uses those counts in the original
formula. To reproduce them independently, use a read-only connection to the research database and run

```bash
python -m scripts.research.hu5_freeze_risk_changes --source-dir data/cache/hu5-filings --output /tmp/hu5-risk-changes.csv.gz
```

The rebuild reads stored passages when the filing matches its original hash. If a filing has
changed, it requires the original bytes at `<source-dir>/<original SHA-256>.htm` and verifies them
before parsing. The rebuild must reproduce the uncompressed CSV checksum
`ecb30d44565932506bcad167b1f927cb04e6bf140833d8b22bba5864472960c5` before writing a copy.

The study runs on request. Once the last required trading session has occurred, prepare the price
files under the existing market-data policy. The September artifact lists the original price files
and their checksums. Restoring prices requires the files themselves.

On GitHub, the prepared price files must already exist in an Actions cache accessible from
`main`. The flagship workflow only reads that cache. Use
`gh cache list --ref refs/heads/main --key fdre-market-Linux-` to find its exact key. Then run

```bash
gh workflow run flagship-risk-churn-acceleration.yml --ref main -f market_cache_key=EXACT_CACHE_KEY
```

The workflow checks filing identities, price coverage, and the benchmark and share-class prices
at both ends of each multi-class return window. To use a prepared cache locally, put the price files
in `data/cache/market` and run the same checks and study from the repo root with read access to the
research database.

```bash
python -m scripts.research.market_cache_manifest --verify --manifest /path/to/trusted-price-manifest.json &&
python -m scripts.research.hu5_market_symbology_preflight --require-observed-endpoints --output /tmp/hu5-preflight.json &&
python -m scripts.research.hu5_risk_churn_acceleration_v2 --cache-only --max-uncached-market-fetches 0
```

The [last recorded result](flagship-amended-rerun-2026-09-06.md) is `INSUFFICIENT`.

## Check both intervals in a quarterly score

The original study used the nearest earlier 10-Q to a target of 365 days
before the current period end. That rule had no distance limit. A close match
today could still compare against a much shorter interval in the preceding year.

After [setup](../../../CONTRIBUTING.md#python-environment), run the audit offline
from the repository root. It uses the [verified filing dates and passage counts](../../../src/fdre/research/hu5_filing_snapshot.py)
described above. Add `--details` for the three accessions, dates, publication
times, signed offsets and raw score of every chain. A positive offset means
the chosen period ended after the target date.

```sh
uv run --offline --no-sync python -m scripts.research.hu5_quarterly_audit
uv run --offline --no-sync python -m scripts.research.hu5_quarterly_audit --tolerance-days 30
```

Of 1,130 quarterly pairs, 690 have a second recorded pair and therefore a
[raw acceleration score](../../../src/fdre/research/signals/risk_churn_acceleration.py).
At a seven-day tolerance, **all 690** current comparisons pass. Requiring both
intervals to pass leaves **389**. The 301 flagged chains span 151 issuers.
Their older comparison ends 78 to 281 days after its target. Tolerances from
6 through 77 days give the same split.

For example, American Electric Power's quarter ending June 30, 2026 compares
with June 30, 2025. That earlier quarter compares with September 30, 2024.
The raw score is prior churn minus current churn, `21/69 − 37/39 ≈ −0.64437`.
Across the flagged chains, 228 scores are nonzero. In 69 chains at least one
pair has no Risk Factors passages on either side. The existing formula assigns
those pairs zero churn.

This is a sensitivity check before historical membership and sector adjustments.
It leaves all scores and the frozen experiment unchanged. It uses no returns.

## Replay the corrected quarterly scores

All 301 missing quarters came before the first 10-Q on file for their issuer.
Discarding those scores would have dropped 16 issuers. We recovered the earlier
10-Qs from [EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
and kept the same 690 decision dates. Run both versions offline with

```sh
uv run --offline --no-sync python -m scripts.research.hu5_quarterly_audit --compare
```

| Before membership and sector adjustments | Original v3 | Corrected v4 |
| --- | ---: | ---: |
| Quarterly scores | 690 | 690 |
| Issuers with quarterly scores | 153 | 153 |
| Scores with both intervals within seven days of a year | 389 | 690 |
| Largest interval error | 281 days | 6 days |
| Scores with an empty passage comparison | 153 | 153 |

The [replay](../../../src/fdre/research/hu5_quarterly.py) runs the same panel
selector and scoring function as the research pipeline. It keeps the later two
filings fixed and changes the earliest filing in each affected comparison.
For American Electric Power, the new source is [June 2024](https://www.sec.gov/Archives/edgar/data/4904/000000490424000081/aep-20240630.htm).
Its score becomes `25/71 − 37/39 ≈ −0.59661`. Across the 301 corrections,
222 values changed and 51 switched sign. The other 389 quarterly scores and
all 3,307 annual scores retained their values and source filings. The separate
[return comparison](../../evaluations/eval_results.md#quarterly-return-comparison)
found no clear predictive improvement on 279 later filings.

New panels allow a seven-day difference to accommodate 53-week fiscal years.
Each earlier filing must already have been public when the next filing became
available. If the live database lacks a qualifying quarter, the panel leaves
the comparison unavailable. It never fetches filings during a request.
The original study and stored v3 panels still replay the original rule.

### Source checks

The [history file](../../../src/fdre/research/hu5_quarterly_history_20261231.csv.gz)
stores source identifiers, primary filenames, dates, hashes and four passage
counts per pair. The additional filings serve only as comparison sources.
The uncompressed CSV has SHA-256
`23a229450616ee70fdd3db81478bbe55a2a9d27777028b71fc1824d3e7e677bd`.

To verify the counts independently, use each issuer's SEC submissions to check
the accession, form, reporting date and acceptance time. Retrieve both primary
documents with [the SEC client](../../../src/fdre/ingestion/sec_client.py).
Remove the variable trailing script inserted by the SEC web server before
checking the filing hashes. All 301 middle filings matched their frozen hashes.
Keep the frozen publication time for each existing filing. Use the SEC acceptance
time for each newly recovered filing.

Use the [original parser](https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/6218163414ac7657feb5239ea6c3738e566f9fa2/src/fdre/parsing/html_filing_parser.py)
to reproduce the study's section boundaries. Apply `_texts_by_section` to
Risk Factors and `_risk_factor_changes` to each pair in [panel.py](../../../src/fdre/research/panel.py).
All 301 middle passage counts matched the frozen counts. Add `--details` to
the comparison command to inspect each score and its three sources.

## Replay the quarterly return comparison

The [protocol](quarterly-returns-protocol.md) fixes the dates, input hashes,
and decision rule. With the private first-run cache in
`data/cache/quarterly-returns/`, run from the repository root

```sh
uv run --offline --no-sync python -m scripts.research.hu5_quarterly_returns
```

The command reads local files only. Compare the output with the
[first run](../../../data/evals/results/hu5-quarterly-returns-v1/first-run.json).
Use `--cache-dir` for a different directory. The optional `--save-pairs`
writes one private row per filing and refuses to overwrite an existing file.

The cache contains two inputs.

* `mapping.json` is the output of `write_hu5_multiclass_lineage` on the
  [frozen panel](../../../src/fdre/research/hu5_frozen_cohort.py)'s
  `resolve_mapping` result. It records the securities that belonged to each
  issuer on the filing date.
* The 139 `tiingo_*.json` files hold adjusted closes for 138 securities and
  SPY. They cover January 2, 2025 through June 18 or July 10, 2026. The
  replay checks the entire SPY calendar and the prices against the hashes in
  the protocol before computing any returns. A fresh download may contain
  revised adjustments. Treat it as a different dataset.

The repository contains the aggregate results and the hash of the private
rows. A fresh checkout alone cannot reproduce the prices.

## Replay the risk content test

This [separate test](risk-content-protocol.md) uses the 275 later quarterly
filings. It compares how much new text the company added with how strongly
that text suggests the business has already suffered harm.

The [predictions](../../../data/evals/results/hu5-risk-content-v1/predictions.json)
include both filing identifiers, sentence and word counts, a hash of the
added sentences, and scores. To repeat the return calculation with the
private first-run price files and `mapping.json` in `data/cache/risk-content/`,
run

```sh
uv run --offline --no-sync python -m scripts.research.hu5_risk_content
```

Use `--cache-dir` to point at a different copy of those files. The command
checks the predictions, trading calendar, security mapping and all 41 price
files before calculating results. It never downloads prices or runs a model.
The optional `--save-pairs` records private, filing-level returns once.

### Rebuild the text scores

Rebuilding requires the 550 SEC documents for the current and prior
filings in [reserved_filings](../../../src/fdre/research/hu5_risk_content.py).
Store each primary HTML document under its frozen SHA-256 as the filename,
without an extension. If the SEC added a variable script at the end, follow
the [source checks](#source-checks). Every file must match its frozen hash.

With the [local model and optional packages](../../evaluations/local_nli.md#reproduce-the-results)
already cached, set `SOURCES` to that directory and choose a new predictions
path. The preparation step has no access to returns through its inputs.

```sh
HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false uv run --offline --no-sync \
  --with torch==2.9.1 --with transformers==4.57.6 \
  python -m scripts.research.hu5_risk_content --prepare-from "$SOURCES" \
  --predictions /tmp/risk-content-replay.json
```

Compare the accessions, sentence hashes and scores with the frozen
predictions. Model outputs can vary slightly across machines. The return
calculation accepts only the exact first-run predictions.

## Replay the risk volatility test

The [volatility test](risk-volatility-protocol.md) uses the frozen disclosure
scores and private price cache from the return comparison above. It reads
the full series of daily prices. Run it with

```sh
uv run --offline --no-sync python -m scripts.research.hu5_risk_content --volatility
```

Use `--cache-dir` if the price files and `mapping.json` are in another
directory. The command checks the dates and prices for every share class
and stops if a required close is missing. It needs no database connection,
model weights or API credentials. Compare the output with the
[first run](../../../data/evals/results/hu5-risk-volatility-v1/first-run.json).

To keep a private copy of the measurements, add `--save-pairs`. The command
writes `paired-volatility.jsonl` once and leaves the earlier return files
alone. In these rows, `original` counts words and `corrected` measures the
model's support for harm. The volatility fields are daily rates in decimal
form. For example, 0.02 means a daily move of 2% on a root mean square basis.
