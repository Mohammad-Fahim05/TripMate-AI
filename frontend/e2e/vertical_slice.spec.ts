import { expect, test } from "@playwright/test";

test("Delhi to Jaipur trip, consumer UI copy, INR formatting, Technical Details drawer, activity edit, and mobile layout", async ({
  page,
}) => {
  await page.goto("/");

  // Consumer-friendly hero & nav copy
  await expect(
    page.getByRole("heading", {
      name: /Plan a Realistic, Budget-Checked India Trip in Minutes/i,
    })
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "How It Works" }).first()).toBeVisible();

  // Footer live health check passes in fake mode with zero API keys
  await expect(page.getByText(/API OK \(0\.1\.0\)/i)).toBeVisible();
  await expect(page.getByText(/fake/i).first()).toBeVisible();

  // Fill required trip inputs
  const originSelect = page.getByLabel("Origin City");
  const destSelect = page.getByLabel("Destination City");
  await expect(originSelect).toBeEnabled();
  await originSelect.selectOption("Delhi");
  await destSelect.selectOption("Jaipur");

  await page.getByLabel("Start Date").fill("2026-12-10");
  await page.getByLabel("End Date").fill("2026-12-12");
  await page.getByLabel("Travelers").fill("2");
  await page.getByLabel("Total Budget (INR)").fill("25000");
  await page.getByLabel("Preferences / Notes").fill("Heritage forts and palaces");

  await page.getByRole("button", { name: "Plan Trip" }).click();

  // Wait for human progress completion & inspect Technical Details drawer toggle
  await expect(page.getByRole("heading", { name: /Trip Plan Ready/i })).toBeVisible({
    timeout: 20_000,
  });
  const techToggle = page.getByRole("button", { name: /Technical & Guardrail Details/i });
  await expect(techToggle).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByText(/Total time:/i)).toBeHidden();
  await techToggle.click();
  await expect(techToggle).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText(/Total time:/i)).toBeVisible();

  // Validated result checks: Trip Cost Estimate, INR formatting, Free label, provenance & accessible map
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Trip Cost Estimate" })).toBeVisible();
  await expect(
    page.getByText(/Based on typical local rates · Reviewed Dec 2026/i)
  ).toBeVisible();
  await expect(page.getByText(/Range:\s*₹[\d,]+\s*–\s*₹[\d,]+/)).toBeVisible();
  await expect(page.getByText("Free").first()).toBeVisible();
  await expect(page.getByRole("region", { name: /Interactive trip map showing/i })).toBeVisible();
  await expect(page.getByText("ESTIMATE").first()).toBeVisible();
  await expect(page.getByText("DEMO").first()).toBeVisible();

  // Remove the first paid attraction (Amer Fort) and confirm cost estimate updates
  const removeAmerBtn = page.getByRole("button", { name: "Remove Amer Fort" });
  await expect(removeAmerBtn).toBeVisible();
  const initialSummaryText = await page.getByLabel("Generated Trip Plan").innerText();
  await removeAmerBtn.click();

  await expect(removeAmerBtn).toBeHidden({ timeout: 10_000 });
  await expect(async () => {
    const updatedText = await page.getByLabel("Generated Trip Plan").innerText();
    expect(updatedText).not.toEqual(initialSummaryText);
  }).toPass({ timeout: 10_000 });

  // Switch transport mode from train to bus and verify cost updates
  const afterRemoveText = await page.getByLabel("Generated Trip Plan").innerText();
  const switchBusBtn = page.getByRole("button", {
    name: "Select transport bus rate_bus_intercity_delhi_jaipur",
  });
  await expect(switchBusBtn).toBeVisible();
  await switchBusBtn.click();
  await expect(async () => {
    const afterSwitchText = await page.getByLabel("Generated Trip Plan").innerText();
    expect(afterSwitchText).not.toEqual(afterRemoveText);
  }).toPass({ timeout: 10_000 });

  // Reload browser and verify active cookie session restores saved plan & Session History
  await page.reload();
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toBeVisible({
    timeout: 15_000,
  });

  // Verify 375px mobile viewport stacks cleanly without horizontal page overflow
  await page.setViewportSize({ width: 375, height: 812 });
  const hasHorizontalOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 1
  );
  expect(hasHorizontalOverflow).toBe(false);

  await page.getByRole("button", { name: /session history/i }).click();
  await expect(page.getByText(/Session Trip History/i)).toBeVisible();
  await expect(page.getByRole("button", { name: /Delhi → Jaipur/i })).toBeVisible();
});
