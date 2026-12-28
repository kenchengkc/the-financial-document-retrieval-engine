import { expect, test } from "@playwright/test";
import examples from "../app/lab/ratios/examples.json";

test("withholds both inputs before release, including after a metric change", async ({ page }) => {
  await page.goto("/lab");
  await page.getByRole("link", { name: "Explore financial ratios" }).click();
  await expect(page).toHaveURL(/\/lab\/ratios$/);
  await page.getByRole("radio", { name: /Before acceptance/ }).check();
  await expect(page.locator('a[href*="sec.gov"]')).toHaveCount(0);
  await expect(page.getByText("Insufficient evidence")).toBeVisible();
  const metric = page.getByRole("combobox", { name: "Metric" });
  const other = examples.find((item) => item.metric !== examples[0].metric)!;
  await metric.selectOption(other.metric);
  await expect(page.getByText("Insufficient evidence")).toBeVisible();
  await expect(page.getByRole("radio", { name: /Before acceptance/ })).toBeChecked();
  const times = page.getByRole("group", { name: "Evidence cutoff" }).locator("time");
  const available = Date.parse(other.available_at);
  await expect(times.first()).toHaveAttribute("datetime", new Date(available - 1000).toISOString());
  await expect(times.last()).toHaveAttribute("datetime", new Date(available).toISOString());
  await expect(page.locator('a[href*="sec.gov"]')).toHaveCount(0);
  const claim = page.getByRole("region", { name: /^What was/ });
  await expect(claim).not.toContainText(other.value);
  await expect(claim).not.toContainText(other.numerator.displayed);
  await expect(claim).not.toContainText(other.denominator.displayed);
  await page.getByRole("radio", { name: /At acceptance/ }).check();
  await expect(page.getByRole("region", { name: "Source cells" })).toBeVisible();
  await expect(page.getByRole("group", { name: "Ratio source" })).toHaveCount(0);
});

test("distinguishes a reported ratio from a calculation on the same filing", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab/ratios");
  const answer = page.getByRole("region", { name: /^What was/ }).locator("strong");
  const reported = page.getByRole("button", { name: "As reported" });
  for (const [company, printed, anchor] of [
    ["Chevron", "1.1", "ide8717194b4f4760a110dbf39ab1f2e5_247"],
    ["IBM", "0.91:1", "i8ff0180b0cc14fc2a3beaa9a33458adb_376"],
  ]) {
    const filing = examples.find((item) => item.company === company && item.metric === "current_ratio")!;
    await page.getByLabel("Company").selectOption(filing.accession_number);
    await expect(answer).toHaveText(filing.value + "×");
    await reported.click();
    await expect(answer).toHaveText(printed);
    const summary = page.getByRole("region", { name: "Reported figures" });
    await expect(summary.getByRole("link")).toHaveAttribute("href", filing.source_url + "#" + anchor);
    await expect(summary.getByRole("cell")).toHaveText([filing.numerator.displayed, filing.denominator.displayed, printed]);
    await expect(page.getByRole("region", { name: "Source cells" })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    await page.getByRole("radio", { name: /Before acceptance/ }).check();
    await expect(answer).toHaveText("Insufficient evidence");
    await expect(reported).toHaveCount(0);
    await expect(summary).toHaveCount(0);
    await expect(page.locator('a[href*="sec.gov"]')).toHaveCount(0);
    await page.getByRole("radio", { name: /At acceptance/ }).check();
    await page.getByRole("button", { name: "Calculated" }).click();
    await expect(answer).toHaveText(filing.value + "×");
  }
});

test("shows each signed result and links both cells to the selected filing on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/lab/ratios");
  for (const item of examples) {
    await page.getByRole("combobox", { name: "Metric" }).selectOption(item.metric);
    await page.getByRole("combobox", { name: "Company" }).selectOption(item.accession_number);
    const claim = page.getByRole("region", { name: /^What was/ });
    await expect(claim).toContainText(item.company);
    const suffix = item.unit === "multiple" ? "×" : "%";
    await expect(claim).toContainText(item.value.replace("-", "−") + suffix);
    const sources = page.getByRole("region", { name: "Source cells" });
    for (const input of [item.numerator, item.denominator]) {
      const link = sources.getByRole("link").filter({ hasText: input.concept });
      await expect(link).toHaveAttribute("href", item.source_url + "#" + input.fact_id);
      await expect(link).toContainText(input.label);
      const signed = (input.amount.startsWith("-") ? "−$" : "$") + input.displayed;
      await expect(link).toContainText(signed);
      await expect(claim).toContainText(signed);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
});

test("keeps the period, sign and reported units in the calculation", async ({ page }) => {
  await page.goto("/lab/ratios");
  await page.getByLabel("Metric").selectOption("operating_margin");
  await page.getByLabel("Company").selectOption({ label: "Boeing · 10-Q" });
  const claim = page.getByRole("region", { name: /^What was/ });
  await expect(claim).toContainText("Apr 1, 2025 to Jun 30, 2025");
  await expect(claim).toContainText("−$176 million ÷ $22,749 million × 100");
  await page.getByLabel("Company").selectOption({ label: "Netflix · 10-Q" });
  await expect(claim).toContainText("$3,774,694 thousand ÷ $11,079,166 thousand × 100");
});
