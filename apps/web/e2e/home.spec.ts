import { expect, test, type Page } from "@playwright/test";

import evidence from "../app/home-evidence.json";

const recorded = evidence.recorded_answer;

const coverage = {
  catalog_count: 5794,
  sp500_catalog_count: 499,
  indexed_count: 499,
  sp500_indexed_count: 498,
  document_count: 1200,
  searchable_filing_count: 300,
  historical_filing_count: 900,
  latest_filing_date: "2026-11-02",
  last_embedding_update_at: "2026-10-20T19:32:15Z",
  last_successful_update_at: "2026-11-02T19:32:15Z",
  chunk_count: 345678,
  indexed_tickers: ["META"],
};

async function mockData(page: Page) {
  await page.route("**/fdre-api/**", (route) =>
    route.fulfill({ status: 503, json: { detail: "Not mocked" } }),
  );
  await page.route("**/coverage", (route) => route.fulfill({ json: coverage }));
}

const hero = (page: Page) => page.locator("#top");
const dateButton = (page: Page, date: string) =>
  page.getByRole("group", { name: "Example date" }).getByRole("button", { name: date });

test("hides the filing and its answer on the date before the SEC accepted it", async ({ page }) => {
  const accepted = Date.parse(recorded.filing.accepted_at);
  expect(Date.parse(recorded.as_of.before)).toBeLessThan(accepted);
  expect(Date.parse(recorded.as_of.after)).toBeGreaterThanOrEqual(accepted);

  await mockData(page);
  await page.goto("/");
  const sky = hero(page).locator("[data-sun]");
  const filing = page.getByRole("figure", { name: "Drawing of Meta’s 10-Q" });
  const quote = hero(page).getByRole("blockquote");
  const source = hero(page).getByRole("link", { name: /Meta’s 10-Q/ });

  await expect(dateButton(page, "Oct 30, 2025")).toHaveAttribute("aria-pressed", "true");
  await expect(quote).toHaveText(`“${recorded.quote}”`);
  await expect(hero(page).getByText("Recorded example, saved July 11, 2026.")).toBeVisible();
  await expect(filing).toContainText(`${recorded.quote} ${recorded.following_text}`);
  await expect(source).toHaveAttribute("href", recorded.filing.url);
  await expect(sky).toHaveAttribute("data-sun", "up");
  const height = await hero(page).evaluate((element) => element.clientHeight);

  await dateButton(page, "Oct 29, 2025").click();
  await expect(dateButton(page, "Oct 29, 2025")).toHaveAttribute("aria-pressed", "true");
  await expect(hero(page).getByText("a search as of this date leaves it out")).toBeVisible();
  await expect(filing.getByText("Not filed yet")).toBeVisible();
  await expect(filing.getByText(recorded.quote)).toBeHidden();
  await expect(quote).toHaveCount(0);
  await expect(source).toHaveCount(0);
  await expect(sky).toHaveAttribute("data-sun", "down");
  expect(await hero(page).evaluate((element) => element.clientHeight)).toBe(height);

  await dateButton(page, "Oct 30, 2025").click();
  await expect(quote).toHaveText(`“${recorded.quote}”`);
  await expect(filing.getByText("Not filed yet")).toHaveCount(0);
});

for (const width of [1440, 768, 390, 320]) {
  test(`draws the line from the answer to its sentence at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await mockData(page);
    await page.goto("/");
    const end = hero(page).locator("svg circle");
    await expect(end).toBeVisible();
    const gap = await end.evaluate((dot) => {
      const sentence = document.querySelector("figure mark")!.getClientRects()[0];
      const point = dot.getBoundingClientRect();
      return {
        x: sentence.left - (point.left + point.width / 2),
        y: Math.abs(sentence.top + sentence.height / 2 - (point.top + point.height / 2)),
      };
    });
    expect(gap.x).toBeGreaterThan(0);
    expect(gap.x).toBeLessThan(12);
    expect(gap.y).toBeLessThan(2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}

test("moves the sun without animation when the reader prefers less motion", async ({ page }) => {
  await mockData(page);
  await page.goto("/");
  const durations = () =>
    hero(page)
      .locator("[data-sun] div")
      .evaluateAll((parts) => parts.map((part) => getComputedStyle(part).transitionDuration));
  expect(await durations()).toContain("1.1s");
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(new Set(await durations())).toEqual(new Set(["0s"]));
});

test("asks the hero question in the Ask workspace", async ({ page }) => {
  await mockData(page);
  const asked: string[] = [];
  const reason =
    "No passage matched your question closely enough. Try adding a company name and reporting period.";
  await page.route("**/answer", (route) => {
    asked.push(route.request().postDataJSON().question);
    return route.fulfill({
      json: {
        answer_run_id: 7,
        question: asked[0],
        rewritten_queries: [],
        route: ["text"],
        answer: null,
        confidence: null,
        abstained: true,
        abstention_reason: reason,
        evidence: [],
        citations: [],
        financial_facts: [],
        retrieval_gate: { passed: false, max_score: 0 },
        trace: [],
        latency_ms: 40,
      },
    });
  });
  await page.goto("/");
  await page.getByRole("tab", { name: /Screen/ }).click();

  const box = page.getByRole("textbox", { name: "Your question" });
  await expect(box).toHaveValue(recorded.question);
  await box.fill("What did Apple say about tariffs?");
  await box.press("Enter");

  await expect(page.getByRole("tab", { name: /^Ask/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("textbox", { name: "Ask a financial filing question" })).toHaveValue(
    "What did Apple say about tariffs?",
  );
  await expect(page.getByText(reason)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Research console" })).toBeInViewport();
  expect(asked).toEqual(["What did Apple say about tariffs?"]);

  await box.fill("   ");
  await expect(hero(page).getByRole("button", { name: "Ask" })).toBeDisabled();
});

test("opens each research tool from the list and from its own address", async ({ page }) => {
  await mockData(page);
  await page.goto("/");
  const tools = page.getByRole("region", { name: "Research tools" });
  const selected = page.getByRole("tab", { selected: true });

  await tools.getByRole("link", { name: "Compare two filings" }).click();
  await expect(page.getByRole("heading", { name: "Compare filing disclosures" })).toBeInViewport();
  await expect(selected.first()).toContainText("Retrieve");
  await expect(page).toHaveURL(/#compare$/);

  await hero(page).getByRole("link", { name: "Search with your own date" }).click();
  await expect(page.getByLabel("As-of date")).toBeVisible();

  await tools.getByRole("link", { name: "Screen companies" }).click();
  await expect(page.getByRole("textbox", { name: "Theme to scan" })).toBeVisible();

  await tools.getByRole("link", { name: "Read the studies" }).click();
  await expect(selected.first()).toContainText("Signals");

  await tools.getByRole("link", { name: "Ask a question" }).click();
  await expect(page.getByRole("textbox", { name: "Ask a financial filing question" })).toBeVisible();

  await page.goto("about:blank");
  await page.goto("/#compare");
  await expect(page.getByRole("heading", { name: "Compare filing disclosures" })).toBeInViewport();
});

test("shows the recorded run counts and the Apple comparison from the saved evidence", async ({ page }) => {
  await mockData(page);
  await page.goto("/");
  const run = page.getByRole("region", { name: "From ten passages to one quote" });
  await expect(run).toContainText(`took ${recorded.latency_seconds} seconds`);
  await expect(run.getByRole("listitem").locator("strong")).toHaveText(
    [recorded.retrieved, recorded.reranked, recorded.gate_passed, recorded.cited].map(String),
  );
  await expect(page.getByRole("region", { name: "Research tools" })).toContainText(
    `${evidence.filing_comparison.materially_changed_count} rewritten passages`,
  );
});

test("reads coverage from the API and says so when it is loading or down", async ({ page }) => {
  let release = () => {};
  const pending = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/fdre-api/**", (route) => route.fulfill({ status: 503, json: {} }));
  await page.route("**/coverage", async (route) => {
    await pending;
    await route.fulfill({ status: 503, json: {} });
  });
  await page.route("**/coverage", (route) => route.fulfill({ json: null }), { times: 1 });
  const region = page.getByRole("region", { name: "Filing coverage" });
  const figures = region.locator("dd");

  await page.goto("/");
  await expect(figures).toHaveText(["Loading", "Loading", "Loading", "Loading"]);
  release();
  const unavailable = ["Unavailable", "Unavailable", "Unavailable", "Unavailable"];
  await expect(figures).toHaveText(unavailable, { timeout: 10_000 });
  await expect(page.getByRole("region", { name: "Data coverage" }).locator("dd")).toHaveText(unavailable);
  await expect(region.getByRole("status")).toContainText("some counts are missing");

  await page.unrouteAll();
  await mockData(page);
  await page.reload();
  await expect(figures).toHaveText(["498", "1,200", "345,678", "Nov 2, 2026"]);
  await expect(region).toContainText("300 with searchable passages");
  await expect(region.getByRole("status")).toContainText("We check the SEC daily");
});
