# Does the wording of a new risk disclosure predict returns?

December 31, 2026. This is a separate test of the 275 quarterly scores
[reserved in the last comparison](quarterly-returns-protocol.md). We inspected
filing text and source coverage before freezing this plan. We have not
calculated these returns, fitted a model to returns or selected a rule by its
performance. The historical cohort is known, so this is a retrospective test.

## Sample

Screen every 10-Q first available from April 1 through September 1, 2026
in New York in the corrected replay at `6b845a4`. Verify the original
documents against their frozen hashes. Require the same issuer's matching
quarter a year earlier, already public at the decision. Parse both documents
with the same current HTML parser. Require one explicit Item 1A Risk
Factors heading with text on each side. End at the next section heading.
Ignore tables, page numbers and standalone table-of-contents labels.

Join wrapped lines, split bullets and sentences, and retain capitalized,
punctuated sentences of 8 to 160 alphabetic words. Exclude report references
and statements of no change. Match lowercased word sequences, ignoring dates
and punctuation, and count a sentence once even if repeated. A rewrite can
count as new. We do not assume the economic risk itself first arose this year.

Test every filing with at least one qualifying sentence absent a year earlier.
That gives **61 filings from 38 issuers**. A missing section or no new
sentence leaves no content to compare. Report these exclusions separately.
Do not filter on the model's answers or price availability.

## Two predictions on the same text

* **Amount** is the negative number of words in the added sentences.
* **Content** is the negative mean of the local model's support for the claim
  “The company has already suffered harm to its business or financial results.”
  Score each added sentence once with the [pinned DeBERTa model](../../../src/fdre/evals/local_nli.py)
  at revision `fa2804872c3b4bd748f38c0185cc85775361e735`. Averaging gives
  each sentence equal weight. The model's scores are not calibrated probabilities
  of harm.

Higher values predict higher subsequent returns in both cases. Fix the
predictions before joining any outcomes. For context, also report the
negative fraction of sentences added or removed across both sections,
the corrected v4 passage score, and the correlation of content with returns
after accounting for amount in the ranks. These checks cannot select a winner.

## Decision

Use the [previous study's](quarterly-returns-protocol.md) event-date security
mapping, equal treatment of Alphabet's two classes, adjusted return from
session +1 to +63 less SPY on exactly those dates, and checks for complete
endpoints. The first session is the trading day whose close follows the
filing. No filings in the test occurred on an early close.

Compare Spearman rank correlations with average ranks for ties. Use the
content correlation minus the amount correlation. Draw 2,000 paired samples
of issuers with replacement (seed 17) for a 95% percentile interval,
keeping all observations from the same issuer together. Require the
interval and both filing-quarter differences to be strictly positive for
a content win, or strictly negative for an amount win. Otherwise report
inconclusive. Show April–June and July–September 1 separately. The second
group also starts after the July 2 end of the previous benchmark's returns.
This interval measures variation across issuers in these periods. The
return windows overlap and the sample covers only two filing seasons.

SHA-256 of the 61 sorted accessions joined by line feeds is
`4b07a883fb4fea2bc1de20e4ce423821ab218fb9c55f6c46ef2268f9c3bf9370`.
The equivalent digest for SPY trading dates from April 1 to December 4 is
`c7841e889dac1aa7754648d58e4431d998c27e7b8460f4a966ea53f9a94c3383`.
Preserve the first results and keep market data and individual outcomes
private. The [original study](flagship-amended-rerun-2026-09-06.md) is unchanged.

## Price coverage check before scoring

One of the 61 windows crosses a merger. The original AVB price series ends
on August 17, before the October 29 exit for `0000915912-26-000020`.
[AvalonBay's closing filing](https://www.sec.gov/Archives/edgar/data/915912/000110465926097833/tm2623381d1_8k.htm)
specifies 2.793 Vivmark shares per AVB share. The
[closing announcement](https://www.sec.gov/Archives/edgar/data/915912/000110465926097833/tm2623381d1_ex99-1.htm)
identifies VMRK as the combined company's symbol from August 18.

Keep AVB as the filing-date security. Follow the exchange ratio, assuming
fractional share exposure and no fees, and reinvest dividends. The equivalent
October 29 close on the adjusted AVB scale is

```
(AVB adjusted / raw close on August 17)
× 2.793 × VMRK raw close on August 18
× (VMRK adjusted close on October 29 / adjusted close on August 18)
```

Use the same endpoint for every score. No pre-merger VMRK prices enter
the return. This clarification precedes any return calculation and does
not change the sample, dates, scoring or decision rule.

SHA-256 of the 41 private Tiingo files, sorted by filename, each filename
followed by a null byte and the file bytes, is
`e3bca23bc2ac855438fc75204a152bb8b831bcc669dc982bb10c1d04c1949d9c`.

## What counts as new wording

The exclusion list catches common phrases such as “no material changes.”
It cannot recognize every paraphrase. For example, one filing refers to
“no such material developments,” which passes the filter. A sentence can
also describe the resolution of a risk. Keep the original 61 cases. The test
compares wording that passed the same rules in both years. It cannot tell
whether a company has taken on a genuinely new risk.
