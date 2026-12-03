import { expect, test } from "@playwright/test";

test("Delhi to Jaipur full vertical slice works in fake mode with zero API keys", async ({
  page,
}) => {
  await page.goto("/");

  // Phase 1 health check passes
  await expect(page.getByText(/OK \(0\.1\.0\)/i)).toBeVisible();
  await expect(page.getByText("fake")).toBeVisible();

  // Destinations loaded from /api/v1/destinations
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

  // Job polling reaches COMPLETED and renders validated plan + BudgetSummary + provenance badges
  await expect(page.getByText(/Pipeline Status:\s*COMPLETED/i)).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toBeVisible();
  await expect(page.getByText(/Budget Summary \(INR Decimal\)/i)).toBeVisible();
  await expect(page.getByText(/Day-by-Day Itinerary/i)).toBeVisible();
  await expect(page.getByText("ESTIMATE").first()).toBeVisible();
  await expect(page.getByText("DEMO").first()).toBeVisible();
});
