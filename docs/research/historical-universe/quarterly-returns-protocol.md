# Quarterly return comparison, December 31, 2026

This protocol fixes the comparison before calculating returns. It tests whether
the [year-ago correction](README.md#replay-the-corrected-quarterly-scores)
at `e3b0751` improves how well a filing's score ranks its subsequent return.
It is a retrospective test. The filing histories have been inspected and some
prices were cached for earlier research. Neither rule was trained on these
returns. This test cannot establish performance on untouched future data.

## Which filings count

Reserve the first half of 2025 as earlier history. Test all **279** quarterly
filings from **137** issuers first available July 1, 2025 through March 31, 2026
in New York. This ends at the last full filing quarter covered by the local
price history at the primary horizon. Leave the later 275 scores unevaluated.
Show the earlier 136 filings separately for context after the test. Their
returns can overlap the test period and never enter its estimates.

Pair by accession and require identical issuers, publication times, current
and prior filings, and current churn. Compare raw prior minus current
risk-factor churn from v3 and v4, including tied scores and empty comparisons.
Use only evidence available at each decision. No fitting, peer normalization,
threshold selection or changes to the [original study](flagship-amended-rerun-2026-09-06.md).

## What to measure

Use the frozen event-date security mapping. Measure the simple return from
adjusted close at session +1 to adjusted close at +63, less SPY on the same
dates. The event session is the first trading day whose close follows
publication. Use the existing 4 p.m. New York cutoff. No events fall on
[early closes](https://ir.theice.com/press/news-details/2024/NYSE-Group-Announces-2025-2026-and-2027-Holiday-and-Early-Closings-Calendar/default.aspx).
Average both Alphabet share-class returns as one issuer observation. Use
[BNY's renamed series](https://www.bny.com/corporate/global/en/about-us/newsroom/press-release/bny-announces-planned-change-of-stock-ticker-symbol-to-bny-130465.html)
for BK prices while retaining BK in the historical mapping. Require every
endpoint and the complete benchmark calendar. Stop on any missing observation.

The primary statistic is the change in pooled Spearman correlation
(corrected minus original), with tied ranks averaged. Higher scores predict
higher excess returns. For a 95% percentile interval, draw 2,000 paired
bootstrap samples with seed 17, resampling issuers with replacement and
keeping all filings of each selected issuer together. This measures issuer
uncertainty conditional on these dates. Overlapping windows and common market
shocks limit what it says about other periods.

Call an improvement only if the interval is above zero and the change stays
positive when omitting each test quarter in turn. Apply the symmetric rule for
a deterioration. Otherwise report inconclusive. Show each quarter separately
and the 134 test filings whose older source changed, even if the score stayed
the same. These are diagnostics. They cannot replace the primary comparison.

## Frozen inputs

Use the two panel snapshots `2f29096581a886e6` and `322c7f4e900f6251`.
SHA-256 identifiers for the first run follow.

| Input | Digest |
| --- | --- |
| Test accessions sorted and joined by line feeds | `a56812dbd461125b09559e49da1432ed5b4e5291a6820fbf34972b5be53c146b` |
| HU-5 outcome mapping | `17c668c61da943beb48c9f3dd58325ab7222bb3836d21774eacfa07b0f704cd2` |
| Private event lineage JSON | `d45be77f7e65b46a5c95a51e939a3659d677de81f65da03e83443d6bbafc1bf8` |
| SPY trading dates, January 2, 2025 through July 10, 2026, ISO dates joined by line feeds | `da793f68be300c13676d5bc6aae381b7683c15143b7c23d3ec4b01717ff985a8` |
| Tiingo adjusted closes in that range, historical symbols, `market_data_version` | `8d66796ff0a3a30caa09173393605fbc3a956223568379e4c189e09a6e301a80` |

Keep price files and individual outcomes private. Record the first-run
aggregates and a digest of the individual results. Never select a more
favorable window or change the scoring rule in response to these outcomes.
