# Keyword search on three new SEC reports

On December 31, 2026, an isolated Neon branch imported two 10-Qs and one
10-K. Search found the expected phrase in its first five results for all six
queries. Screen showed the exact phrase in its first two excerpts for five of
the six queries. In the local replay, Costco's top excerpt said “membership fee revenue” when the query used “membership fees”.

| SEC report | Query | First exact phrase in search | Exact phrase in Screen evidence |
| --- | --- | ---: | --- |
| [NVIDIA 10-Q](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000101/nvda-20261025.htm) | Data Center revenue | 1 | Yes |
| NVIDIA 10-Q | export controls | 1 | Yes |
| [Broadcom 10-K](https://www.sec.gov/Archives/edgar/data/1730168/000173016826000094/avgo-20261101.htm) | VMware | 1 | Yes |
| Broadcom 10-K | semiconductor solutions | 1 | Yes |
| [Costco 10-Q](https://www.sec.gov/Archives/edgar/data/909832/000090983226000185/cost-20261122.htm) | membership fees | 4 | No |
| Costco 10-Q | comparable sales | 1 | Yes |

## What the test covers

The six phrases were selected before downloading the reports. Local testing
exposed irrelevant matches from query expansion, so these are development
examples. The pilot measured whether the new passages could be found without
buying embeddings. It cannot establish how well they compete with Voyage
results across the full corpus.

- Prepare the filings with the SEC submission timestamps and publish together
  on an isolated copy of the database. Use local hash query vectors and no
  reranking. The copy had no matching document vectors for that provider.
- Call `search_documents` with the three accession numbers, no ticker filter,
  the target's acceptance time and five results. Match case-insensitively,
  collapsing whitespace. Require the expected accession and the exact phrase.
- Run `execute_research_screen` with all three tickers, both forms, the same
  cutoff and two excerpts per company. Check the source accession as well as
  the company. One second before acceptance, no target appeared in six searches
  or three Screen checks. An unrelated query returned no keyword matches.
- The local PostgreSQL replay after adding cover-page validation and adjusting
  phrase scoring produced the same ranks and exact matches.

## Compatibility with existing searches

A separate offline comparison used PostgreSQL 14, local hash vectors and
75 reviewed evidence excerpts for 80 development questions. With all
passages indexed, the top ten results and scores stayed identical for every
question. With seven cross-company targets available only as text, the number
of answerable questions whose expected passage appeared in the first ten
results rose from 61 of 75 to 64 of 75. No previously found target was lost.
Moving each issuer-specific target to keyword search in turn preserved all
59 prior hits across 68 questions.

These fixtures omit some filing dates. The comparison measures changes on
the same excerpts and filters. The SEC sample above tests real timestamps.

## Database use

The branch added 2,094 passages and zero embeddings. Publishing the three
filings and their coverage counts took 20.1 seconds from the test client.
The documents, elements and passages occupied about 3.71 MB as stored rows.
The affected relations grew by only 270,336 bytes because PostgreSQL can reuse
space. A fresh local PostgreSQL database grew by 5.70 MB including indexes.
Use the larger figure for planning and measure again after a larger batch.

The branch ran at 0.25 compute units and expired after about eight minutes.
Even continuous use for that interval comes to about 0.033 compute-unit hours
or $0.0036 at the [Launch rate](https://neon.com/docs/introduction/plans).
This is a compute estimate based on branch lifetime. Neon had not posted
a separate charge for the branch when the test finished.

At the same bytes per passage, five full 50,000-passage batches would add
about 0.68 GB, or $0.24 for every full month those data remain stored.
Five 12-minute runs at the project's maximum of 8 compute units would cost
about $0.85 in compute before idle time. Source sizes, index growth, retries,
query load and compute scaling can change both estimates.

The existing December spend exceeded the $10 target. Production imports
remained off. See the [monthly budget check](../operations/cost_budget.md#weekly-filing-imports).
