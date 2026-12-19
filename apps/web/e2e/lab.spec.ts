import { expect, test } from "@playwright/test";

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
