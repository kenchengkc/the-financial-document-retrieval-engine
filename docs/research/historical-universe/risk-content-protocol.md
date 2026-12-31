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
