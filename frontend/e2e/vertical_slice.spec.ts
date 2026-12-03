import { expect, test } from "@playwright/test";

test("Delhi to Jaipur trip, consumer UI copy, INR formatting, Technical Details drawer, activity edit, and mobile layout", async ({
  page,
}) => {
  await page.goto("/");

  // Simplified Navbar & clean consumer Footer checks
  await expect(
    page.getByRole("heading", {
      name: /Plan a Realistic, Budget-Checked India Trip in Minutes/i,
    })
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "Plan Trip" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Destinations" })).toBeVisible();
  await expect(page.getByRole("link", { name: /How It Works/i })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Data & Trust/i })).toHaveCount(0);
  await expect(page.getByText("Plan smart, budget-checked trips across India.")).toBeVisible();
  await expect(
    page.getByText("Map & place data © OpenStreetMap contributors · Prices shown are estimates.")
  ).toBeVisible();
  await expect(
    page.getByText(/Session data is stored anonymously via browser cookie and can be deleted anytime/i)
  ).toBeVisible();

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

  // Validated result checks: Disclaimer banner, Trip Cost Estimate, INR formatting, foreign fee note, provenance & accessible map
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toBeVisible();
  await expect(
    page.getByText("Estimates only — verify fares, schedules, and entry fees before booking.")
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Trip Cost Estimate" })).toBeVisible();
  await expect(
    page.getByText(/Based on typical local rates · Reviewed Dec 2026/i)
  ).toBeVisible();
  await expect(page.getByText(/Range:\s*₹[\d,]+\s*–\s*₹[\d,]+/)).toBeVisible();
  await expect(page.getByText(/Foreign nationals:\s*₹550\/person/i)).toBeVisible();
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

  // Edit Day 2 to pick a free-entry attraction and verify "Free" label renders cleanly
  const editDayBtns = page.getByRole("button", { name: "Edit Day" });
  await editDayBtns.nth(1).click();
  await page.getByLabel("Activity 1 Attraction").selectOption("att_jai_07");
  await page.getByRole("button", { name: "Save Day Changes" }).click();
  await expect(page.getByText("Jal Mahal Lake Promenade")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Free").first()).toBeVisible();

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

  // Regenerate Day 1 and confirm day section remains populated cleanly
  const regenerateDay1Btn = page.getByRole("button", { name: "Regenerate Day 1" });
  await expect(regenerateDay1Btn).toBeVisible();
  await regenerateDay1Btn.click();
  await expect(page.getByRole("heading", { name: /Day 1 · 2026-12-10/i })).toBeVisible({
    timeout: 10_000,
  });

  // Reload browser and verify active cookie session restores saved plan & Session History
  await page.reload();
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toBeVisible({
    timeout: 15_000,
  });

  // Verify 360x800 mobile viewport stacks cleanly across form, chart, map & Session History drawer
  await page.setViewportSize({ width: 360, height: 800 });
  const checkNoHorizontalOverflow = async () =>
    page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  expect(await checkNoHorizontalOverflow()).toBe(true);
  await expect(page.getByRole("button", { name: "Plan Trip" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Trip Cost Estimate" })).toBeVisible();
  await expect(page.getByRole("region", { name: /Interactive trip map showing/i })).toBeVisible();

  await page.getByRole("button", { name: /session history/i }).click();
  await expect(page.getByText(/Session Trip History/i)).toBeVisible();
  await expect(page.getByRole("button", { name: /Delhi → Jaipur/i })).toBeVisible();
  expect(await checkNoHorizontalOverflow()).toBe(true);

  // Delete session data via UI -> clears history and confirms deletion
  await page.getByRole("button", { name: "Delete My Session Data" }).click();
  await page.getByRole("button", { name: "Confirm Delete" }).click();
  await expect(
    page.getByText("Your session data has been permanently deleted.")
  ).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: /close session history/i }).click();
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toHaveCount(0);
});
