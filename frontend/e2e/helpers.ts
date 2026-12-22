import { expect, Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

export async function startNewRun(page: Page) {
  const name = "Browser test " + randomUUID();
  await page.getByRole("button", { name: "New run" }).click();
  await page.getByLabel("Scenario name").fill(name);
  await page.getByRole("button", { name: "Start simulation" }).click();
  await expect(
    page.getByLabel("Simulation").locator("option:checked"),
  ).toContainText(name);
  await expect(page.getByText("110 of 110 units")).toBeVisible();
}
