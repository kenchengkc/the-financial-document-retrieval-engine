import { expect, test } from "@playwright/test";
import comparison from "../app/lab/comparison.json";
import direction from "../app/lab/direction.json";
import grammar from "../app/lab/grammar.json";
import hybrid from "../app/lab/hybrid.json";
import payment from "../app/lab/payment.json";
import revised from "../app/lab/revised.json";
import scope from "../app/lab/scope.json";
import scoped from "../app/lab/scoped.json";
import transaction from "../app/lab/transaction.json";
import transfer from "../app/lab/transfer.json";

test("checks the claim date independently of the evidence cutoff", async ({ page }) => {
  await page.goto("/lab");
  const controls = page.getByRole("region", { name: "Experiment controls" });
  const verdict = page.getByRole("region", { name: /^Had / });
  const dates = controls.getByRole("group", { name: "Closed by" }).getByRole("radio");
  await expect(verdict.getByRole("heading")).toContainText("Microsoft");
  await expect(verdict.getByText("Yes", { exact: true }).first()).toBeVisible();
  const citation = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Cited passage", exact: false }) });
  const originalLink = await citation.getByRole("link").getAttribute("href");
  expect(originalLink).toMatch(/^https:\/\/www\.sec\.gov\//);
  await dates.first().check();
  await expect(verdict.locator("strong")).toHaveText("No");
  await controls.getByRole("radio", { name: /Just before filing/ }).check();
  await expect(verdict.locator("strong")).toHaveText("Insufficient evidence");
  await expect(controls.getByLabel("Change the evidence")).toBeDisabled();
  await expect(page.locator(`a[href="${originalLink}"]`)).toHaveCount(0);
  await dates.last().check();
  await expect(verdict.locator("strong")).toHaveText("Insufficient evidence");
});

test("keeps edited disclosures distinct from original citations", async ({ page }) => {
  await page.goto("/lab");
  const edits = page.getByLabel("Change the evidence");
  const verdict = page.getByRole("region", { name: /^Had / }).locator("strong");
  const cited = page.getByRole("article").filter({ has: page.getByRole("heading", { name: /Cited passage/ }) });
  const original = await cited.getByRole("link").getAttribute("href");
  await edits.selectOption("planned");
  await expect(verdict).toHaveText("Insufficient evidence");
  const simulated = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Simulated passage" }) });
  await expect(simulated).toBeVisible();
  await expect(simulated.getByRole("link")).toHaveCount(0);
  await expect(page.locator(`a[href="${original}"]`)).toHaveCount(0);
  await edits.selectOption("paraphrase");
  await expect(verdict).toHaveText("Yes");
  await edits.selectOption("removed");
  await expect(page.getByText(/Simulated removal/)).toBeVisible();
  await expect(verdict).toHaveText("Insufficient evidence");
  await page.getByLabel("Acquisition").selectOption("ecolab-ovivo");
  await expect(edits).toHaveValue("original");
  await expect(verdict).toHaveText("Insufficient evidence");
  await expect(page.getByText("Expected answer for this trial: Yes.")).toBeVisible();
});

test("the confidence cutoff controls this answer and the measured pilot coverage", async ({ page }) => {
  await page.goto("/lab");
  const slider = page.getByRole("slider", { name: "Minimum confidence" });
  const metrics = page.getByRole("region", { name: "When should the lab answer?" });
  const verdict = page.getByRole("region", { name: /^Had / }).locator("strong");
  await slider.focus();
  await slider.press("End");
  await expect(slider).toHaveAttribute("aria-valuetext", "100%");
  await expect(verdict).toHaveText("Answer withheld");
  await expect(metrics.getByText("No answered trials")).toBeVisible();
  await slider.press("Home");
  await expect(verdict).toHaveText("Yes");
  await expect(metrics.getByText("No answered trials")).toHaveCount(0);
  await expect(metrics.getByText(/20 had enough evidence/)).toBeVisible();
});

test("keeps the controls and filing passage usable on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/lab");
  await page.getByLabel("Acquisition").selectOption("franklin-apera");
  await page.getByLabel("Change the evidence").selectOption("earlier");
  await expect(page.getByRole("heading", { name: "Simulated passage" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

test("compares both closing dates per buyer on a separate set of companies", async ({ page }) => {
  await page.goto("/lab");
  const table = page.getByRole("table", { name: "Can a small language model read the closing date?" });
  for (const method of ["Text rule", "Date only", "DeBERTa v3 small"]) {
    await expect(table.getByRole("columnheader", { name: method, exact: true })).toBeVisible();
  }
  const primary = table.getByRole("row", { name: /Buyers with both dates correct/ });
  const counts = comparison.methods.map((method) => `${method.both_dates}/${comparison.issuers}`);
  await expect(primary.getByRole("cell")).toHaveText(counts);
  const threshold = page.getByRole("slider", { name: "Minimum confidence" });
  await threshold.focus();
  await threshold.press("End");
  await expect(primary.getByRole("cell")).toHaveText(counts);
  await page.setViewportSize({ width: 320, height: 720 });
  expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
});

test("shows all four readers on the same earlier-close trials at 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab#hybrid-comparison");
  const section = page.getByRole("region", { name: /leave the dates to code/ });
  const table = section.getByRole("table");
  const headers = table.getByRole("columnheader");
  await expect(headers).toHaveCount(5);
  for (const name of ["Text rule", "Date only", "DeBERTa v3 small", "Hybrid"]) {
    await expect(table.getByRole("columnheader", { name, exact: true })).toBeVisible();
  }
  const earlier = table.getByRole("row", { name: /Earlier close correctly answered yes/ });
  await expect(earlier.getByRole("cell")).toHaveText(
    hybrid.methods.map((method) => `${method.earlier}/${hybrid.issuers}`),
  );
  await expect(section.getByRole("link")).toHaveAttribute("href", /\/docs\/evaluations\/hybrid_nli\.md$/);
  expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
});

test("compares recognition and date reversals on the fourth set of buyers", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab#closing-recognition");
  const section = page.getByRole("region", { name: /revised hybrid recognize/ });
  const table = section.getByRole("table");
  const readers = revised.methods.filter(({ name }) =>
    ["DeBERTa v3 small", "Hybrid", "Revised hybrid"].includes(name),
  );
  await expect(table.getByRole("columnheader")).toHaveText(["Measure", ...readers.map((m) => m.name)]);
  await expect(table.getByRole("row", { name: /both dates correct/ }).getByRole("cell")).toHaveText(
    readers.map((m) => `${m.both_dates}/${revised.issuers}`),
  );
  await expect(table.getByRole("row", { name: /Yes changed to no/ }).getByRole("cell")).toHaveText(
    readers.map((m) => String(m.reversals)),
  );
  await expect(section.getByRole("link")).toHaveAttribute("href", /\/docs\/evaluations\/closing_recognition\.md$/);
  expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
});

test("separates the four previous misses from unseen buyers and fictional cases", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab#closing-clauses");
  const section = page.getByRole("region", { name: /fixes work on other filings/ });
  const table = section.getByRole("table");
  await expect(table.getByRole("row", { name: /Previous misses/ }).getByRole("cell")).toHaveText(["0/4", "4/4"]);
  await expect(table.getByRole("row", { name: /New buyers/ }).getByRole("cell")).toHaveText(
    scoped.methods.slice(-2).map((m) => `${m.both_dates}/${scoped.issuers}`),
  );
  await expect(table.getByRole("row", { name: /Fictional/ }).getByRole("cell")).toHaveText(["2/12", "4/12"]);
  await expect(section.getByRole("link")).toHaveAttribute("href", /closing_clauses[.]md$/);
  expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
});

test("shows the grammar comparison and its date checks at 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab#acquisition-grammar");
  const section = page.getByRole("region", { name: /grammar help identify the buyer/ });
  const table = section.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveText(["Measure", "Current hybrid", "Grammar hybrid"]);
  await expect(table.getByRole("row", { name: /both dates/ }).getByRole("cell")).toHaveText(
    grammar.methods.map((method) => `${method.both_dates}/${grammar.issuers}`),
  );
  for (const label of [/before disclosure/, /earlier close/]) {
    await expect(table.getByRole("row", { name: label }).getByRole("cell")).toHaveText(["0", "0"]);
  }
  await expect(section.getByRole("link")).toHaveAttribute("href", /acquisition_grammar[.]md$/);
  expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
});

test("separates the seller examples from filing coverage on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab#acquisition-direction");
  const section = page.getByRole("region", { name: /buyer or the seller/ });
  const table = section.getByRole("table");
  await expect(table.getByRole("row", { name: /One-word/ }).getByRole("cell")).toHaveText(["0/32", "32/32"]);
  await expect(table.getByRole("row", { name: /Varied/ }).getByRole("cell")).toHaveText(["2/24", "7/24"]);
  await expect(table.getByRole("row", { name: /Real filings/ }).getByRole("cell")).toHaveText(
    direction.methods.map((method) => `${method.both_dates}/${direction.issuers}`),
  );
  await expect(section.getByRole("link")).toHaveAttribute("href", /acquisition_direction[.]md$/);
  expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
});

test("shows the payment comparison separately from the seller check", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab#acquisition-payments");
  const section = page.getByRole("region", { name: /who got paid/ });
  const table = section.getByRole("table");
  await expect(table.getByRole("row", { name: /Name swaps/ }).getByRole("cell")).toHaveText(["4/32", "31/32"]);
  await expect(table.getByRole("row", { name: /Varied/ }).getByRole("cell")).toHaveText(["2/24", "3/24"]);
  await expect(table.getByRole("row", { name: /Real filings/ }).getByRole("cell")).toHaveText(
    payment.methods.map((m) => `${m.both_dates}/${payment.issuers}`),
  );
  await expect(section.getByRole("link")).toHaveAttribute("href", /acquisition_payments[.]md$/);
  expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
});

test("reports prior misses, new examples and filing coverage separately", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab#acquisition-transfers");
  const section = page.getByRole("region", { name: /which purchases did the reader miss/i });
  const table = section.getByRole("table");
  await expect(table.getByRole("row", { name: /Earlier pairs/ }).getByRole("cell")).toHaveText(["3/24", "17/24"]);
  await expect(table.getByRole("row", { name: /New pairs passed/ }).getByRole("cell")).toHaveText(["4/32", "5/32"]);
  await expect(table.getByRole("row", { name: /False confirmations/ }).getByRole("cell")).toHaveText(["6/32", "6/32"]);
  await expect(table.getByRole("row", { name: /Real filings/ }).getByRole("cell")).toHaveText(
    transfer.methods.map((m) => `${m.both_dates}/${transfer.issuers}`),
  );
  await expect(section.getByRole("link")).toHaveAttribute("href", /acquisition_ownership[.]md$/);
  expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
});

for (const study of [
  {
    anchor: "acquisition-scope", name: /company or its bonds/, report: scope,
    earlier: ["6/32", "0/32"], errors: ["8/32", "3/32"],
    recognized: "25/32", passed: ["17/32", "22/32"], link: /acquisition_scope[.]md$/,
  },
  {
    anchor: "acquisition-transactions", name: /seller or the target/, report: transaction,
    earlier: ["3/32", "0/32"], errors: ["6/48", "2/48"],
    recognized: "35/48", passed: ["30/48", "34/48"], link: /acquisition_transactions[.]md$/,
  },
]) {
  test(`shows false confirmations and coverage for ${study.anchor} on a narrow screen`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 720 });
    await page.goto(`/lab#${study.anchor}`);
    const section = page.getByRole("region", { name: study.name });
    const table = section.getByRole("table");
    const cells = (name: RegExp) => table.getByRole("row", { name }).getByRole("cell");
    await expect(cells(/Earlier false/)).toHaveText(study.earlier);
    await expect(cells(/New false/)).toHaveText(study.errors);
    await expect(cells(/purchases recognized/)).toHaveText([study.recognized, study.recognized]);
    await expect(cells(/New pairs/)).toHaveText(study.passed);
    await expect(cells(/Real filings/)).toHaveText(
      study.report.methods.map((m) => `${m.both_dates}/${study.report.issuers}`),
    );
    await expect(section.getByRole("link")).toHaveAttribute("href", study.link);
    expect(await table.evaluate((el) => el.scrollWidth <= el.parentElement!.clientWidth)).toBe(true);
  });
}
