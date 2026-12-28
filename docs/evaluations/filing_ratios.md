# Checking a calculation against its filing

Given a specific original 10-K or 10-Q, calculate the current ratio at period end
or the operating margin for the year or single quarter. A missing input requires
abstention. Check one second before SEC acceptance and at acceptance. Acceptance
is a timing proxy. Public dissemination can occur later.

## Protocol

The development set covers 20 filings selected for layout and accounting
edge cases. The external set takes every 2026-dated 10-K or 10-Q HTML file
up to 10,000,000 bytes in
[edgartools fixtures](https://github.com/dgunning/edgartools/tree/fae502bcbdf8d729dc8fa99dafc65c7484afd6bd/tests/fixtures/html).
Use the directory ticker's registrant and ask both questions. Keep all six
filings, including any unsupported cases.

A separate model read the statements and checked the tags without access to
predictions. The references lack human review. Amounts in the CSV are signed
display units. Multiply by ten raised to the listed scale to get dollars.
A vertical bar separates accepted duplicate IDs for the same input.

- Rank the outermost body tables in a known filing using BM25. Try the metric
  name, then its input names. Count both tagged cells anywhere in five tables
  or a reviewed alternative table. The lists of alternatives are incomplete.
- Compare the first two matching consolidated USD inputs at the same period
  end with the duration and agreement checks. Both methods get the same cells.
  Check signed amounts, source IDs and period. Also check the final value,
  unit, report identity and hash for the API's calculation.
- Count unsupported answers, correct refusals and premature answers separately.
  Keep the guarded calculation opt-in. Require at least one additional correct
  external pair without extra errors before claiming improved selection.

This is a filing-level test. It cannot measure issuer search, deployed hybrid
retrieval or free-form question answering.

## First external run

The first run found both inputs and the correct value in 9 of 11 answerable
cases. The first-match rule found 10 pairs, including one that the checked
path declined. Both abstained on GE's missing GAAP operating income. All 12
early queries abstained. BM25 covered 4 pairs by metric name and 7 by inputs.

Both missed answers involved total revenue and a narrower customer-contract
amount. Cheniere reports 19,976 and 19,464 million dollars. Viper reports
1,395 and 1,346 million. Choosing the first match gets Cheniere right and
Viper wrong. Rejecting both avoids the error but loses a valid answer.

## Revenue rule and quarterly test

The [FASB examples](https://xbrl.fasb.org/impguidance/Rev2_TIG/revenue_2.pdf)
distinguish mixed revenue from contracts alone. When a consolidated table
contains both `OperatingIncomeLoss` and `Revenues`, use that broader concept
over customer-contract revenue for the same period. Conflicting totals
still block an answer. Replaying the six annual reports gives 11/11 after
this change. Those reports are now development evidence.

Test the revised rule once on original fiscal Q2 10-Qs ending in 2026 for
AMGN, CSCO, DIS, HON, MCD, MMM, MRK, SHW, TRV and VZ. Use both questions
and keep every outcome. No substitutions. Quarter and year-to-date figures
can share an end date. Compare first-match and checked selection with the
same scoring rules as above. Require a paired gain without additional wrong
answers or early releases to claim an improvement on these filings.

## First quarterly run

Both methods selected 14/14 supported pairs and made two unsupported
calculations in six negative cases. The checked path abstained 20/20 times
before acceptance. Input names covered 14/14 sources versus 12/14 for
metric names. Neither calculation method beat the other on this split.

Disney and Honeywell tagged total segment profit as `OperatingIncomeLoss`
without dimensions. The statements reconcile that profit to pretax income.
The consolidated income statements give no GAAP operating subtotal.

## Confirmation sample

Require the operating result and revenue in one table, in the same context
as an income tax or net income line. Reject explicit segment and adjusted
labels. This conservative rule can miss valid statements split across
tables. Balance sheet inputs may still span tables.

For the final check, take both questions on the original fiscal Q2 filings
ending in 2026 for DE, UPS, GEHC, LMT, TXN, SBUX, ABT, T, CMCSA, WBD,
KHC, GM, F, DAL and UAL. The initial 20-name list lost CAT, NKE, PFE, C and
GS because their filings were in the original exploratory data. No other
exclusions or replacements. Compare correct pairs and unsupported answers
separately. Report counts even when tied.

On the first run both selectors recovered 27 of 28 supported pairs and
withheld answers on both unsupported requests. All 30 early requests
abstained. The methods tied. Both missed Kraft Heinz's net sales, tagged
as customer-contract revenue **including** assessed tax.

BM25 coverage rose from 15/28 with metric names to 24/28 with input
names. Ten cases improved and one regressed. This comparison uses only
the tables in a known filing. It does not test deployed search.
