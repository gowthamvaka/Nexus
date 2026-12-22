import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { readFileSync } from "node:fs";
import { startNewRun } from "./helpers";

const token =
  process.env.OPERATOR_TOKEN ||
  readFileSync("../.env", "utf8")
    .split(/\r?\n/)
    .find((line) => line.startsWith("OPERATOR_TOKEN="))!
    .slice(15);

test("accessibility checks for sign-in and the dashboard", async ({ page }) => {
  const scan = () =>
    new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
      .analyze();
  const issues = async () =>
    (await scan()).violations.map((v) => ({
      id: v.id,
      targets: v.nodes.map((node) => node.target),
    }));
  await page.goto("/");
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await issues()).toEqual([]);
  await page.getByLabel("Operator token").fill(token);
  await page.getByText("Connect to Nexus").click();
  await startNewRun(page);
  await expect(page.getByRole("button", { name: "New run" })).toBeEnabled();
  expect(await issues()).toEqual([]);
  const supplier = page.getByRole("button", { name: /Supplier 1 180 chips/ });
  await supplier.focus();
  await supplier.press("Enter");
  await expect(supplier).toHaveAttribute("aria-pressed", "true");
  await supplier.press("Space");
  await expect(supplier).toHaveAttribute("aria-pressed", "false");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await issues()).toEqual([]);
});
