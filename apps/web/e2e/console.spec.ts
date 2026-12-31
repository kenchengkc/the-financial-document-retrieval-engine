import { expect, test, type Page, type Route } from "@playwright/test";

const coverage = {
  catalog_count: 5794,
  sp500_catalog_count: 499,
  indexed_count: 495,
  sp500_indexed_count: 495,
  document_count: 997,
  searchable_filing_count: 940,
  historical_filing_count: 50,
  latest_filing_date: "2026-07-15",
  last_embedding_update_at: "2026-07-14T19:30:33Z",
  last_successful_update_at: "2026-07-16T19:30:33Z",
  chunk_count: 1065227,
  indexed_tickers: ["AAPL"],
};

async function mockBase(page: Page) {
  await page.route("**/fdre-api/**", (route) => route.abort());
  await page.route("**/health", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "ok" }) }),
  );
  await page.route("**/coverage", (route) => route.fulfill({ json: coverage }));
  await page.route("**/companies**", (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: "{}" }),
  );
}

function candidate(date: string, form: string, chunkId: number) {
  return {
    chunk_id: chunkId,
    text: "Services revenue grew on the strength of the installed base.",
    metadata: { ticker: "AAPL", form_type: form, filing_date: date, section: "MD&A", element_type: "text" },
    dense_score: 0.51,
    sparse_score: 0.4,
    hybrid_score: 0.55,
    rerank_score: 0.69,
    rank: 1,
  };
}

async function expectNoHorizontalOverflow(page: Page) {
  const dimensions = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  expect(dimensions.scrollWidth).toBe(dimensions.clientWidth);
}

async function expectNoBoxOverlap(page: Page, leftSelector: string, rightSelector: string) {
  const overlap = await page.evaluate(
    ([left, right]) => {
      const first = document.querySelector(left);
      const second = document.querySelector(right);
      if (!first || !second) return true;
      const a = first.getBoundingClientRect();
      const b = second.getBoundingClientRect();
      return !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top);
    },
    [leftSelector, rightSelector],
  );
  expect(overlap).toBe(false);
}

test("runs an as-of filing search and forwards the date filter", async ({ page }) => {
  await mockBase(page);
  let sentBody: { filters?: { as_of?: string } } = {};
  await page.route("**/search", async (route) => {
    sentBody = JSON.parse(route.request().postData() ?? "{}");
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        query: "services revenue growth",
        rewritten_queries: ["services revenue growth"],
        filters: {},
        results: [candidate("2025-10-31", "10-K", 1), candidate("2025-10-31", "10-K", 2)],
        latency_ms: 1100,
      }),
    });
  });

  await page.goto("/");
  await page.getByRole("tab", { name: /Retrieve/ }).click();
  await expect(page.getByRole("heading", { name: "Retrieve", exact: true })).toBeVisible();

  await page.getByLabel("Search query").fill("services revenue growth");
  await page.getByLabel("As-of date").fill("2026-01-01");
  await page.locator(".retrieve-form button[type=submit]").click();

  await expect(page.locator(".rr-summary")).toContainText("As-of date: 2026-01-01");
  await expect(page.locator(".retrieve-results .evidence").first()).toBeVisible();
  expect(sentBody.filters?.as_of).toBe("2026-01-01T00:00:00+00:00");
});

test("keeps AAPL search controls from overlapping on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockBase(page);
  await page.route("**/search", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        query: "What is AAPL's current product line",
        rewritten_queries: ["What is AAPL's current product line"],
        filters: {},
        results: [candidate("2025-10-31", "10-K", 1)],
        latency_ms: 900,
      }),
    }),
  );

  await page.goto("/");
  await page
    .getByRole("textbox", { name: "Ask a financial filing question" })
    .fill("What is AAPL's current product line");
  await expectNoBoxOverlap(page, "#question", ".hd-search .go");
  await expectNoHorizontalOverflow(page);

  await page.getByRole("tab", { name: /Retrieve/ }).click();
  await page.getByLabel("Search query").fill("What is AAPL's current product line");
  await expectNoBoxOverlap(page, ".rf-query input", ".rf-query button");
  await expectNoHorizontalOverflow(page);

  await page.locator(".retrieve-form button[type=submit]").click();
  await expect(page.locator(".retrieve-results .evidence").first()).toBeVisible();
  await expectNoHorizontalOverflow(page);
});

test("clears old passages on repeat searches and respects reduced motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockBase(page);
  let release = () => {};
  const pending = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/search", async (route) => {
    const { query } = route.request().postDataJSON();
    if (query === "no match") await pending;
    await route.fulfill({ json: {
      query, rewritten_queries: [query], filters: {}, latency_ms: 23,
      results: query === "no match" ? [] : [candidate("2025-10-31", "10-K", 1)],
    } });
  });
  await page.goto("/");
  await page.getByRole("tab", { name: /Retrieve/ }).click();
  const field = page.getByLabel("Search query");
  await field.fill("services");
  await field.press("Enter");
  await expect(page.locator(".retrieve-results .evidence")).toBeVisible();
  await field.fill("no match");
  await field.press("Enter");
  const shell = page.locator("[data-handoff]");
  await expect(shell).toHaveAttribute("data-handoff", "pending");
  await expect(page.locator(".retrieve-results")).toHaveCount(0);
  await expect(shell).toHaveCSS("display", "none", { pseudo: "after" });
  release();
  await expect(shell).toContainText("No passages matched these filters.");
  await expect(shell).toHaveCSS("transition-property", "none");
  await expect(shell.locator("[inert]")).toBeHidden();
});

test("replaces the scan skeleton with an error and lets the next scan finish", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await mockBase(page);
  let release = () => {};
  const pending = new Promise<void>((resolve) => { release = resolve; });
  let finishRetry = () => {};
  const retry = new Promise<void>((resolve) => { finishRetry = resolve; });
  await page.route("**/research/thematic-scan", async (route) => {
    const { query } = route.request().postDataJSON();
    if (query === "data center constructions") {
      await pending;
      await route.fulfill({ status: 503, json: { detail: "Service unavailable" } });
    } else {
      await retry;
      await route.fulfill({ json: { query, filters: {}, issuer_count: 0, issuers: [], latency_ms: 10 } });
    }
  });
  await page.goto("/");
  await page.getByRole("tab", { name: /Screen/ }).click();
  const theme = page.getByRole("textbox", { name: "Theme to scan" });
  await theme.fill("data center constructions");
  await theme.press("Enter");
  await expect(page.locator("[data-handoff=pending] .issuer-grid")).toBeVisible();
  release();
  const scanError = page.locator(".mode-panel").getByRole("alert");
  await expect(scanError).toContainText("Scan failed");
  await expect(page.locator("[data-handoff]")).toHaveCount(0);
  await theme.fill("data center capacity");
  await theme.press("Enter");
  const shell = page.locator("[data-handoff]");
  await expect(shell).toHaveAttribute("data-handoff", "pending");
  const height = await shell.evaluate((el) => {
    const before = el.getBoundingClientRect().height;
    el.addEventListener("transitionrun", (event) => {
      if (!(event instanceof TransitionEvent) || event.target !== el || event.propertyName !== "--fdre-result-edge") return;
      el.dataset.preservedHeight = String(el.getBoundingClientRect().height >= before - 1);
    });
    return before;
  });
  finishRetry();
  await expect(page.locator(".screen-results")).toContainText("0 issuers");
  await expect(shell).toHaveAttribute("data-preserved-height", "true");
  await expect.poll(() => shell.evaluate((el) => el.getBoundingClientRect().height)).toBeLessThan(height / 2);
  await expect(scanError).toHaveCount(0);
});

test("renders the company coverage in data status", async ({ page }) => {
  await mockBase(page);
  let releaseCoverage = () => {};
  const pending = new Promise<void>((resolve) => { releaseCoverage = resolve; });
  await page.route("**/coverage", async (route) => {
    await pending;
    await route.fulfill({ json: coverage });
  });
  await page.route("**/companies**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total: 2,
        companies: [
          { ticker: "KKR", cik: "1", name: "KKR & Co. Inc.", exchange: "NYSE", document_count: 2, chunk_count: 14849, indexed: true },
          { ticker: "AAPL", cik: "2", name: "Apple Inc.", exchange: "Nasdaq", document_count: 2, chunk_count: 1053, indexed: true },
        ],
      }),
    }),
  );

  await page.goto("/");
  const foundation = page.locator(".data-foundation");
  await expect(foundation).toContainText("Data status");
  await expect(page.locator(".foundation-company").first()).toContainText("KKR");
  const figures = foundation.getByRole("region", { name: "Data coverage" }).locator("dd");
  await expect(figures).toHaveText(["Loading", "Loading", "Loading", "Loading"]);
  releaseCoverage();
  await expect(figures).toHaveText(["495", "940", "50", "Jul 14, 2026"]);
  await expect(page.locator(".foundation-stat").first()).toContainText("495");
});

test("uses a fresh foundation snapshot without waking the data service", async ({ page }) => {
  const cachedAt = Date.now();
  await page.addInitScript(
    ({ savedAt }) => {
      window.localStorage.setItem(
        "fdre.foundation.v3",
        JSON.stringify({
          savedAt,
          data: {
            coverage: {
              catalog_count: 5794,
              sp500_catalog_count: 499,
              indexed_count: 498,
              sp500_indexed_count: 498,
              document_count: 2766,
              searchable_filing_count: 2766,
              historical_filing_count: 0,
              latest_filing_date: null,
              last_embedding_update_at: null,
              last_successful_update_at: null,
              chunk_count: 2715610,
              indexed_tickers: ["AAPL", "MSFT"],
            },
            companies: [
              { ticker: "ARE", cik: "1", name: "Alexandria", exchange: "NYSE", document_count: 13, chunk_count: 42236, indexed: true },
              { ticker: "AAPL", cik: "2", name: "Apple", exchange: "Nasdaq", document_count: 13, chunk_count: 6056, indexed: true },
            ],
          },
        }),
      );
    },
    { savedAt: cachedAt },
  );

  let releaseRequests = () => {};
  const requestsPending = new Promise<void>((resolve) => {
    releaseRequests = resolve;
  });
  let foundationRequests = 0;
  const holdRequest = async (route: Route) => {
    foundationRequests += 1;
    await requestsPending;
    await route.fulfill({ status: 503, contentType: "application/json", body: "{}" });
  };
  await page.route("**/health", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "ok" }) }),
  );
  await page.route("**/coverage", holdRequest);
  await page.route("**/companies**", holdRequest);
  await page.route("**/operations/quality**", holdRequest);

  await page.goto("/");
  const foundation = page.locator(".data-foundation");
  await expect(page.locator(".foundation-stat").first()).toContainText("498");
  await expect(foundation.getByRole("region", { name: "Data coverage" }).locator("dd")).toHaveText([
    "498", "2,766", "0", "Unavailable",
  ]);
  await expect(foundation).toContainText("42,236 passages");
  await expect(foundation).not.toContainText("N/A");
  expect(foundationRequests).toBe(0);
  const savedAt = await page.evaluate(() =>
    JSON.parse(window.localStorage.getItem("fdre.foundation.v3")!).savedAt,
  );
  expect(savedAt).toBe(cachedAt);
  releaseRequests();
});

test("rejects stale S&P coverage cache and refetches live coverage", async ({ page }) => {
  const cachedAt = Date.now();
  await page.addInitScript(
    ({ savedAt }) => {
      window.localStorage.setItem(
        "fdre.foundation.v3",
        JSON.stringify({
          savedAt,
          data: {
            coverage: {
              catalog_count: 5794,
              sp500_catalog_count: 499,
              indexed_count: 499,
              sp500_indexed_count: 4,
              document_count: 2766,
              searchable_filing_count: 2766,
              historical_filing_count: 0,
              latest_filing_date: null,
              last_embedding_update_at: null,
              last_successful_update_at: null,
              chunk_count: 2715610,
              indexed_tickers: ["ARE", "MET", "AEP", "BX", "SO"],
            },
            companies: [
              { ticker: "ARE", cik: "1", name: "Alexandria", exchange: "NYSE", document_count: 13, chunk_count: 45698, indexed: true },
              { ticker: "AAPL", cik: "2", name: "Apple", exchange: "Nasdaq", document_count: 13, chunk_count: 6056, indexed: true },
            ],
          },
        }),
      );
    },
    { savedAt: cachedAt },
  );

  let coverageRequests = 0;
  await page.route("**/health", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "ok" }) }),
  );
  await page.route("**/coverage", (route) => {
    coverageRequests += 1;
    return route.fulfill({ json: { ...coverage, indexed_count: 499, sp500_indexed_count: 499 } });
  });
  await page.route("**/companies**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total: 2,
        companies: [
          { ticker: "ARE", cik: "1", name: "Alexandria", exchange: "NYSE", document_count: 13, chunk_count: 45698, indexed: true },
          { ticker: "AAPL", cik: "2", name: "Apple", exchange: "Nasdaq", document_count: 13, chunk_count: 6056, indexed: true },
        ],
      }),
    }),
  );

  await page.goto("/");
  const sp500 = page.locator(".foundation-split span").first();
  await expect(sp500).toContainText("499");
  await expect(sp500).toContainText("S&P 500 universe");
  await expect(sp500).not.toContainText("4 S&P 500 universe");
  expect(coverageRequests).toBeGreaterThan(0);
});

test.describe("filing coverage dates", () => {
  test.use({ timezoneId: "Asia/Hong_Kong" });

  test("distinguishes the latest filing and the search update in UTC", async ({ page }) => {
    await mockBase(page);

    await page.goto("/");
    const update = page
      .getByRole("region", { name: "Filing coverage" })
      .locator("div", { has: page.getByText("Latest filing") })
      .locator("dd");
    await expect(update).toHaveText("Jul 15, 2026");
    await expect(
      page.locator(".foundation-stat").filter({ hasText: "Latest filing" }).locator("strong"),
    ).toHaveText("Jul 15, 2026");
    await expect(page.locator(".foundation-coverage dd").last()).toHaveText("Jul 14, 2026");
  });
});

test("refreshes old cached coverage and never substitutes an import date", async ({ page }) => {
  const legacy = { ...coverage, latest_filing_date: undefined, last_embedding_update_at: undefined };
  await page.addInitScript((oldCoverage) => {
    localStorage.setItem("fdre.foundation.v3", JSON.stringify({
      savedAt: Date.now(),
      data: { coverage: oldCoverage, companies: [] },
    }));
  }, legacy);
  await mockBase(page);
  await page.route("**/coverage", (route) => route.fulfill({
    json: { ...legacy, searchable_filing_count: 955 },
  }));
  await page.goto("/");
  await expect(page.locator(".foundation-coverage dd")).toHaveText([
    "495", "955", "50", "Unavailable",
  ]);
  await expect(page.getByRole("region", { name: "Filing coverage" }).locator("dd").last())
    .toHaveText("Unavailable");
});

test("renders the published signal study", async ({ page }) => {
  await mockBase(page);
  const disclosureStudy = {
    experiment_id: 1,
    experiment_key: "abc",
    code_sha: "deadbeef",
    created_at: "2026-06-20T06:12:36Z",
    report: {
      signal_name: "disclosure_similarity",
      outcome_name: "abnormal_return",
      n_quantiles: 5,
      event_count: 241,
      dataset_version: "dataset-a17f",
      feature_version: "fdre-panel-v1",
      definition: {
        key: "disclosure_similarity",
        label: "Disclosure similarity",
        family: "Language",
        source: "Comparable filing passage fingerprints",
        formula: "Jaccard overlap versus the prior comparable filing",
        thesis: "Persistent disclosures may identify information the market processes slowly.",
        default_outcome: "abnormal_return",
        default_windows: ["0:1"],
        legacy: false,
      },
      quality: {
        status: "Promising",
        reason: "Economically aligned rank evidence is positive across multiple years.",
        multiple_testing_method: "Benjamini-Hochberg across published signal-horizon tests",
        suite_hypotheses: 2,
        best_suite_adjusted_p_value: 0.12,
        peak_absolute_ic: 0.0771,
        direction_stability: 1,
        stability_basis: "annual_periods",
        periods_tested: 2,
        period_sample_minimum: 50,
        best_window: "0:1",
        best_quantile_monotonicity: 0.9,
        outcome_aligned: true,
        horizon_aligned: true,
        preferred_windows: ["0:1"],
      },
      config: {
        benchmark_ticker: "SPY",
        confidence_level: 0.95,
        bootstrap_iterations: 2000,
        random_seed: 17,
        market_timezone: "America/New_York",
        market_close: "16:00",
      },
      results: [
        {
          window: "0:1",
          sample_size: 241,
          information_coefficient: 0.0771,
          ic_t_stat: 1.2,
          quantiles: [
            { quantile: 1, sample_size: 48, mean_abnormal_return: -0.0005 },
            { quantile: 2, sample_size: 48, mean_abnormal_return: -0.0016 },
            { quantile: 3, sample_size: 48, mean_abnormal_return: -0.0051 },
            { quantile: 4, sample_size: 48, mean_abnormal_return: 0.0003 },
            { quantile: 5, sample_size: 49, mean_abnormal_return: 0.0016 },
          ],
          long_short_mean: 0.0021,
          long_short_ci_low: -0.0083,
          long_short_ci_high: 0.0121,
          long_short_p_value: 0.04,
          long_short_adjusted_p_value: 0.12,
          suite_adjusted_p_value: 0.12,
          quantile_monotonicity: 0.9,
        },
      ],
      period_results: [
        { period: "2025", window: "0:1", sample_size: 114, information_coefficient: 0.05, long_short_mean: 0.001 },
        { period: "2026", window: "0:1", sample_size: 127, information_coefficient: 0.08, long_short_mean: 0.003 },
      ],
    },
  };
  const riskStudy = {
    ...disclosureStudy,
    experiment_id: 2,
    experiment_key: "risk",
    report: {
      ...disclosureStudy.report,
      signal_name: "risk_factor_expansion",
      outcome_name: "realized_volatility",
      event_count: 188,
      definition: {
        ...disclosureStudy.report.definition,
        key: "risk_factor_expansion",
        label: "Net risk expansion",
        source: "Item 1A additions and removals",
        formula: "Added passages minus removed passages",
        thesis: "Changing risk disclosures may identify future operating uncertainty.",
        default_outcome: "realized_volatility",
      },
    },
  };
  await page.route("**/research/signal-studies", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ studies: [disclosureStudy, riskStudy] }),
    }),
  );
  await page.route("**/research/signal-study", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(disclosureStudy),
    }),
  );

  await page.goto("/");
  await page.getByRole("tab", { name: /Signals/ }).click();
  await expect(page.locator(".sig-stats")).toContainText("Filing events");
  await expect(page.locator(".sig-card").first()).toContainText("Filing day");
  // raw p=0.04 would read significant; the UI must use adjusted p=0.12.
  await expect(page.locator(".sig-card").first()).toContainText("Does not pass");
  await expect(page.locator(".sig-summary").first()).toContainText("adjusted p = 0.12");
  await expect(page.locator(".period-stability")).toContainText("Annual cross-sections");
  await page.getByRole("tab", { name: /Risk expansion/ }).click();
  await expect(page.locator(".panel-intro")).toContainText("rank forward risk");
  await expect(page.locator(".sig-summary").first()).toContainText(/High.low vol/);

  await page.getByRole("tab", { name: "Compare", exact: true }).click();
  await expect(page.locator(".monitor-table")).toContainText("Disclosure similarity");
  await page.locator(".feature-library > summary").click();
  await expect(page.locator(".feature-library")).toContainText("Filing-delay surprise");
  await expect(page.locator(".feature-library")).toContainText("Backtest-ready");

  await page.getByRole("tab", { name: "Method" }).click();
  await expect(page.locator(".audit-gates")).toContainText("Benjamini-Hochberg");
  await expect(page.locator(".audit-gates")).toContainText("Annual stability");
  await page.locator(".audit-advanced > summary").click();
  await expect(page.locator(".audit-advanced")).toContainText("dataset-a17f");
});

test("compares a filing to its point-in-time comparable", async ({ page }) => {
  await mockBase(page);
  let requestUrl = "";
  await page.route("**/research/filing-differences/**", (route) => {
    requestUrl = route.request().url();
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        company_ticker: "AAPL",
        current_accession: "0000320193-25-000079",
        previous_accession: "0000320193-24-000123",
        current_available_at: "2025-10-31T16:05:00Z",
        previous_available_at: "2024-11-01T16:05:00Z",
        comparison_basis: "prior_annual_period",
        added_count: 1,
        removed_count: 0,
        materially_changed_count: 1,
        changes: [
          {
            change_type: "materially_changed",
            section: "Item 1A · Risk Factors",
            before_text: "The company may experience supply constraints.",
            after_text: "The company experienced supply and capacity constraints.",
            before_fingerprint: "old",
            after_fingerprint: "new",
            similarity: 0.74,
          },
        ],
      }),
    });
  });

  await page.goto("/");
  await page.getByRole("tab", { name: /Retrieve/ }).click();
  await page.getByRole("tab", { name: "Compare filings" }).click();
  await page.getByLabel("Filing accession number").fill("0000320193-25-000079");
  await page.getByLabel("Comparison as-of date").fill("2025-12-31");
  await page.getByRole("button", { name: "Compare filing" }).click();

  await expect(page.locator(".delta-stats")).toContainText("Rewritten");
  await expect(page.locator(".delta-change")).toContainText("Item 1A · Risk Factors");
  await expect(page.locator(".delta-result")).toContainText("as-of date check passed");
  expect(requestUrl).toContain("as_of=2025-12-31T23%3A59%3A59%2B00%3A00");
});

test("queries originally reported facts and builds a point-in-time dataset", async ({ page }) => {
  await mockBase(page);
  let panelRequestUrl = "";
  await page.route("**/research/facts**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        query: {},
        facts: [
          {
            ticker: "MSFT",
            canonical_metric: "revenue",
            concept: "RevenueFromContractWithCustomerExcludingAssessedTax",
            label: "Revenue",
            value: "245122000000",
            unit: "USD",
            period_start: "2024-07-01",
            period_end: "2025-06-30",
            period_type: "duration",
            fiscal_year: 2025,
            fiscal_period: "FY",
            form_type: "10-K",
            accession_number: "0000950170-25-000001",
            filed_at: "2025-07-30",
            available_at: "2025-07-30T16:10:00Z",
            is_amendment: false,
            is_restatement: false,
            source_url: null,
            narrative_evidence: null,
          },
        ],
      }),
    }),
  );
  await page.route("**/research/panel?**", (route) => {
    panelRequestUrl = route.request().url();
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        query: {},
        feature_version: "fdre-panel-v1",
        corpus_snapshot_id: "a17f4d8c9321b445",
        rows: [
          {
            ticker: "MSFT",
            cik: "789019",
            accession_number: "0000950170-25-000001",
            form_type: "10-K",
            period_end: "2025-06-30",
            accepted_at: "2025-07-30T16:10:00Z",
            available_at: "2025-07-30T16:10:00Z",
            is_amendment: false,
            filing_length_tokens: 45000,
            disclosure_similarity: 0.91,
            risk_added_passages: 4,
            risk_removed_passages: 2,
            table_density: 0.08,
            numeric_density: 0.12,
            filing_delay_days: 30,
            revenue_growth: 0.15,
            operating_margin: 0.44,
            net_margin: 0.36,
            capex_to_revenue: 0.26,
            operating_cash_flow_to_revenue: 0.56,
            source_accessions: ["0000950170-25-000001"],
            feature_provenance: {},
            calculation_version: "fdre-panel-v1",
            corpus_snapshot_id: "a17f4d8c9321b445",
            max_source_available_at: "2025-07-30T16:10:00Z",
          },
        ],
      }),
    });
  });

  await page.goto("/");
  await page.getByRole("tab", { name: /Retrieve/ }).click();
  await page.getByRole("tab", { name: "Financial facts" }).click();
  await page.getByLabel("Financial fact tickers").fill("MSFT");
  await page.getByRole("button", { name: "Query facts" }).click();
  await expect(page.locator(".facts-table")).toContainText("245.12B");
  await expect(page.locator(".facts-result")).toContainText("originally reported values");

  await page.getByRole("tab", { name: "Build dataset" }).click();
  await page.getByLabel("Dataset tickers").fill("MSFT");
  await page.getByRole("button", { name: "Preview dataset" }).click();
  await expect(page.locator(".panel-manifest")).toContainText("fdre-panel-v1");
  await expect(page.locator(".panel-manifest")).toContainText("Passed");
  await expect(page.locator(".panel-table")).toContainText("44.0%");
  expect(panelRequestUrl).toContain("limit=25");
});

test("shows searchable and historical filings without requesting operations data", async ({ page }) => {
  await mockBase(page);
  const operationsRequests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/operations/quality")) operationsRequests.push(request.url());
  });
  await page.route("**/coverage", (route) => route.fulfill({
    json: {
      ...coverage,
      document_count: 13525,
      searchable_filing_count: 3493,
      historical_filing_count: 10032,
      latest_filing_date: "2026-12-31",
      last_embedding_update_at: "2026-09-30T23:58:00Z",
      last_successful_update_at: "2027-01-02T19:32:15Z",
    },
  }));

  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/");
  const foundation = page.getByRole("region", { name: "Data status" });
  const detail = foundation.getByRole("region", { name: "Data coverage" });
  await expect(detail.locator("dt")).toHaveText([
    "Companies covered", "Searchable filings", "Historical filings", "Last semantic search update",
  ]);
  await expect(detail.locator("dd")).toHaveText(["495", "3,493", "10,032", "Sep 30, 2026"]);
  await expect(foundation).not.toContainText(/Operations|Vector coverage|Freshness ratio/i);
  await expect(page.locator(".foundation-stats")).not.toContainText("median response time");
  const date = foundation.locator(".foundation-stat strong").filter({ hasText: "Dec 31, 2026" });
  const homeDate = page.getByRole("region", { name: "Filing coverage" }).locator("dd").last();
  await page.evaluate(() => document.fonts.ready);
  expect(await date.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect(await homeDate.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  await expectNoHorizontalOverflow(page);
  const toggle = foundation.getByRole("button", { name: /Data status/ });
  await toggle.click();
  await expect(detail).toBeHidden();
  await toggle.click();
  await expect(detail).toBeVisible();
  expect(operationsRequests).toEqual([]);
});
