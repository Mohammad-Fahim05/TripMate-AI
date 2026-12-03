import { expect, test } from "@playwright/test";

test("Delhi to Jaipur trip, activity removal budget update, and reload history restoration", async ({
  page,
}) => {
  await page.goto("/");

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

  // Wait for 4-agent pipeline completion & validated result
  await expect(page.getByText(/Pipeline Status:\s*COMPLETED/i)).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toBeVisible();
  await expect(page.getByText(/Budget Summary \(INR Decimal\)/i)).toBeVisible();
  await expect(page.getByText(/Interactive Trip Map/i)).toBeVisible();
  await expect(page.getByText("ESTIMATE").first()).toBeVisible();
  await expect(page.getByText("DEMO").first()).toBeVisible();

  // Capture initial Estimated Total and remove the first paid attraction (Amer Fort)
  const removeAmerBtn = page.getByRole("button", { name: "Remove Amer Fort" });
  await expect(removeAmerBtn).toBeVisible();
  const initialSummaryText = await page.getByLabel("Generated Trip Plan").innerText();
  await removeAmerBtn.click();

  await expect(removeAmerBtn).toBeHidden({ timeout: 10_000 });
  await expect(async () => {
    const updatedText = await page.getByLabel("Generated Trip Plan").innerText();
    expect(updatedText).not.toEqual(initialSummaryText);
  }).toPass({ timeout: 10_000 });

  // Switch transport mode from train to bus and verify Decimal budget updates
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

  // Reload browser and verify active cookie session restores the saved plan & Session History
  await page.reload();
  await expect(page.getByRole("heading", { name: /Delhi → Jaipur/i })).toBeVisible({
    timeout: 15_000,
  });

  await page.getByRole("button", { name: /session history/i }).click();
  await expect(page.getByText(/Session Trip History/i)).toBeVisible();
  await expect(page.getByRole("button", { name: /Delhi → Jaipur/i })).toBeVisible();
});
