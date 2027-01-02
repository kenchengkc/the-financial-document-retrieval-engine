# Weekly filing imports and search quality

## Three reports on a Neon branch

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

### What the test covers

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

### Compatibility with existing searches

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

### Database use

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

## Replaying a full batch locally

We started with the most recent filings in the December 30, 2026 SEC index.
The first 54 reports fit in 128 MiB of source HTML. The next one put
the batch over the limit. On local PostgreSQL 16, the weekly command added
42,233 passages and zero embeddings. Tables and indexes grew by 93 MB.
Repeating the command added nothing. This measures local storage growth.
The production database can reuse space and has different write latency.

We ran the same 80 development questions with and without those reports. For
each of the 75 answerable questions, the original collection included the
first reviewed excerpt, indexed with local 64-dimensional hash vectors.
We used the expected ticker and section filters, no date cutoff and no reranker.
Ten questions named companies in the batch.

| Collection | Expected excerpt in the first ten | Mean reciprocal rank, search API |
| --- | ---: | ---: |
| Original excerpts | 65/75 | 0.86 |
| With 54 reports, scores scaled together | 63/75 | 0.84 |
| With 54 reports, prior scores preserved | 65/75 | 0.86 |

The new passages pushed two older NVIDIA excerpts from ranks 1 and 2 to 29
and 30. An issuer search now compares text-only matches against all keyword
hits while keeping the original scale for passages with vectors. All 65
previously found excerpts kept their ranks. Ten remained outside the top ten.
On the original excerpts alone, one search reordered three results with
scores below 0.000001. The expected excerpt stayed first.

In the 54-report collection alone, the six phrases above appeared in the first
five results with a company filter. At the same acceptance cutoffs, four of
six searches without the filter matched the exact phrase and original company.
Other retailers ranked ahead of Costco for “comparable sales”, and
“membership fees” matched different wording.

The website calls `/research/thematic-scan`. It now groups companies using
the full shortlist already retrieved. On the 54 reports, “data center
constructions” returned six companies instead of five. An API regression test
with twelve matching passages from one new filing went from two companies to
six. These development checks do not measure production Voyage rankings or
prove that each additional excerpt is relevant.

## Exact phrases in ticker searches

After the January 2 import, Search missed Nike's 10-Q and Agilent's 10-K in
the first eight results. The keyword search found both passages first. Older
reports with vectors could fill all 50 places before the final ranking step.

For a single ticker, Search now keeps one place for a text-only passage if
it contains the whole query and no such passage made the shortlist. The
query must have at least three distinct search terms after common words are
removed. Only the last place can change. The final ranker still decides
which passages to show. The change adds no database queries or model calls.

When the phrase appears in several passages, Search prefers the one where
it appears closest to the start. Keyword rank breaks ties. In a first live
check using keyword rank alone, Nike moved to first place but Agilent's
disclaimer ranked 11th. Its management discussion mentions the phrase much
earlier in the passage.

We compared against `290d407` on local PostgreSQL 16 with 64-dimensional
hash vectors. For 26 of the 54 new reports we had an older filing from the
same issuer in the local cache. We used one passage per new report and
28,526 passages from 29 earlier reports. We chose six-word phrases with
the weekly verification rule before comparing ranks. Each search used the
ticker and the new filing's availability time.

| Target in the first 50 passages before reranking | Previous | Revised |
| --- | ---: | ---: |
| New filing, at availability | 12/26 | 17/26 |
| New filing, one second earlier | 0/26 | 0/26 |
| Older filing, at the new filing's availability | 18/29 | 18/29 |

Repeating the comparison with all 41 passages containing the chosen phrases
in those 26 reports gave the same counts. The nine remaining new phrases
included “financial statements”. Search inferred a section filter that
excluded the source passage before ranking.
All older targets kept their ranks. This test measures which passages reach
the ranker. It cannot predict their final order in production.

We also ran the 80 development questions against the reviewed excerpts
alone and again with 10,480 text-only passages from 13 other filings. With
reranking off, both versions returned identical top-ten results and scores
for each collection. The expected excerpt appeared in 65 of 75 answerable
searches, with a mean reciprocal rank of 0.860.

## Planning a five-Saturday month

At the [Launch rate](https://neon.com/docs/introduction/plans), five minutes of
idle time after each run adds up to $0.35 at 8 compute units. Including the
jobs and the larger storage estimate above, allow about $1.44 on top of normal
usage. Retained filings continue to incur storage costs after approval expires.

Check [monthly spending](../operations/cost_budget.md#weekly-filing-imports)
and recent compute time before renewing. A database that stays awake between
requests can use more than the import budget in a few days. Check for repeated
calls to `/ready`, which queries PostgreSQL. Use `/health` for recurring checks.
