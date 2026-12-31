# Do new risk disclosures predict volatility?

December 31, 2026. This plan fixes the test before calculating volatility.
Reuse the [61 filings and text scores](risk-content-protocol.md) at
`8aa2234`. The earlier test examined returns over these dates. This is a
retrospective comparison of fixed predictions against a new outcome.
Neither predictor is fitted or selected using these volatility measurements.

## What is fixed

Use all 38 issuers and the same 5,289 sentences. The
[frozen predictions](../../../data/evals/results/hu5-risk-content-v1/predictions.json)
have SHA-256 `37bdde2d5a30ce5b570ce8e574162cb48d20e62add55b0a23c03b3c2530acf60`.
Keep the original selection, publication times, security mapping, trading
calendar and 41 price files. Require every close for every class on every
required session. Never fill gaps or remove a filing based on prices.

Both predictions point toward **higher volatility**. Amount is the number
of words in the added sentences. Content is the local model's mean support
for the claim that harm has already occurred. Reverse the sign of the
stored content score because the return test used the opposite direction.
No new model calls, changes to the wording, or scoring thresholds.

## Outcome

Use the [existing daily volatility measure](../../../src/fdre/research/signals/study.py).
Take the square root of the mean squared daily percentage changes in the
issuer's adjusted price. For example, a gain of 2% and a loss of 2% both
contribute the same squared change. Use closes from session +1 through +63
after the filing event, giving 62 daily changes. The event session is the
first trading session whose close follows publication. Use SPY for the
calendar only. Measure total issuer volatility without subtracting SPY.

Start with equal amounts in each of Alphabet's two share classes and hold
them through the window. Compute daily changes in their combined value.
For AvalonBay, apply the [verified share conversion](risk-content-protocol.md#price-coverage-check-before-scoring)
to every trading day from August 18 through October 29. Include the change
on the conversion date. Use the same starting and ending values as the
return comparison.

## Decision and checks

Compare Spearman rank correlations with average ranks for ties. The primary
difference is content minus word count. Resample companies with replacement
2,000 times using seed 17, keeping both scores and all filings of a company
together. Use the 2.5th and 97.5th percentiles of these differences. For
content to win, the interval and both filing-quarter differences must be
strictly positive. For word count to win, all three must be strictly
negative. Otherwise report inconclusive. A relative win alone cannot
establish that a score is useful.

Report April–June and July–September 1 separately. As secondary checks,
report the correlations for the fraction of sentences added or removed
and for the preceding ten daily price changes measured with the same
volatility formula. Use eleven closes strictly before the filing's New York
calendar date. Also report the partial rank correlation between content and
future volatility after accounting for word count and prior volatility.
These checks do not select a winner. Overlapping windows and only two
filing periods limit what the issuer interval says about other periods.

Keep daily prices and filing-level outcomes private. Publish the first
aggregate result and a digest of the individual measurements separately
from the earlier return study.
