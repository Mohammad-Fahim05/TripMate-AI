import { expect, test } from "@playwright/test";

function futureIsoDate(daysAhead: number): string {
  const dt = new Date(Date.now() + daysAhead * 86_400_000);
  const yyyy = dt.getFullYear();
  const mm = String(dt.getMonth() + 1).padStart(2, "0");
  const dd = String(dt.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

test("Delhi to Jaipur real-pipeline E2E: form, fallback badges, edit, switch, reload, and mobile history delete", async ({
  page,
}) => {
  const startDate = futureIsoDate(7);
  const endDate = futureIsoDate(9);
  await page.goto("/");

  // Simplified Navbar & clean consumer Footer checks
  await expect(
    page.getByRole("heading", {
      name: /Plan a Realistic, Budget-Checked India Trip in Minutes/i,
    })
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "Plan Trip" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Destinations" })).toHaveCount(0);
  await expect(page.getByText("Plan smart, budget-checked trips across India.")).toBeVisible();
  await expect(
    page.getByText("Map & place data © OpenStreetMap contributors · Prices shown are estimates.")
  ).toBeVisible();
  await expect(
    page.getByText(/Session data is stored anonymously via browser cookie and can be deleted anytime/i)
  ).toBeVisible();

  // Fill required trip inputs
  const originInput = page.getByLabel("Origin City");
  const destInput = page.getByLabel("Destination City");
  await expect(originInput).toBeEnabled();
  await originInput.fill("Delhi");
  await destInput.fill("Jaipur");

  await page.getByLabel("Start Date").fill(startDate);
  await page.getByLabel("End Date").fill(endDate);
  await page.getByLabel("Travelers").fill("2");
  await page.getByLabel("Total Budget (INR)").fill("25000");
  await page.getByLabel("Preferences / Notes").fill("Heritage forts and palaces");

  await page.getByRole("button", { name: "Plan Trip" }).click();

  // Wait for human progress completion & inspect Technical Details drawer toggle
  await expect(page.getByRole("heading", { name: /Trip Plan Ready/i })).toBeVisible({
    timeout: 25_000,
  });
  const techToggle = page.getByRole("button", { name: /Technical & Guardrail Details/i });
  await expect(techToggle).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByText(/Total time:/i)).toBeHidden();
  await techToggle.click();
  await expect(techToggle).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText(/Total time:/i)).toBeVisible();

  // Validated result checks: Disclaimer banner, honest fallback notices, Budget Summary, INR formatting & map
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toBeVisible();
  await expect(
    page.getByText("Estimates only — verify fares, schedules, and entry fees before booking.")
  ).toBeVisible();
  await expect(
    page.getByText(/Weather forecast unavailable — itinerary not weather-adjusted/i)
  ).toBeVisible();
  await expect(
    page.getByText(/Straight-line distance \(approximate\)/i).first()
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Budget Summary" })).toBeVisible();
  await expect(page.getByText(/Verified Subtotal \(Flights \+ Hotel\)/i)).toBeVisible();
  await expect(page.getByRole("region", { name: /Interactive trip map showing/i })).toBeVisible();
  await expect(page.getByText(/CACHED_API|Cached API/i).first()).toBeVisible();

  // Remove first scheduled attraction and confirm itinerary updates
  const removeBtn = page.locator('button[aria-label^="Remove "]').first();
  await expect(removeBtn).toBeVisible();
  const removedAriaLabel = (await removeBtn.getAttribute("aria-label")) ?? "";
  await removeBtn.click();
  await expect(page.getByRole("button", { name: removedAriaLabel })).toHaveCount(0, {
    timeout: 10_000,
  });

  // Edit Day 2 to pick another grounded Geoapify fixture attraction
  const editDayBtns = page.getByRole("button", { name: "Edit Day" });
  await editDayBtns.nth(1).click();
  await page.getByLabel("Activity 1 Attraction").selectOption("fix_place_4");
  await page.getByRole("button", { name: "Save Day Changes" }).click();
  await expect(page.getByText("Botanical Step Garden", { exact: true })).toBeVisible({
    timeout: 10_000,
  });

  // Switch flight option and verify budget summary / plan updates
  const beforeSwitchText = await page.getByLabel("Generated Trip Plan").innerText();
  const switchFlightBtn = page
    .locator('button[aria-label^="Select transport flight "]:not([disabled])')
    .first();
  await expect(switchFlightBtn).toBeVisible();
  await switchFlightBtn.click();
  await expect(async () => {
    const afterSwitchText = await page.getByLabel("Generated Trip Plan").innerText();
    expect(afterSwitchText).not.toEqual(beforeSwitchText);
  }).toPass({ timeout: 10_000 });

  // Regenerate Day 1 and confirm day section remains populated cleanly
  const regenerateDay1Btn = page.getByRole("button", { name: "Regenerate Day 1" });
  await expect(regenerateDay1Btn).toBeVisible();
  await regenerateDay1Btn.click();
  await expect(page.getByRole("heading", { name: new RegExp(`Day 1 · ${startDate}`, "i") })).toBeVisible({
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
  await expect(page.getByRole("heading", { name: "Budget Summary" })).toBeVisible();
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
