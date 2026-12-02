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
