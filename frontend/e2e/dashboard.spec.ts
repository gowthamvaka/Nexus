import { test, expect } from "@playwright/test";
import fs from "node:fs";
import { randomUUID } from "node:crypto";
import { startNewRun } from "./helpers";
const token =
  process.env.OPERATOR_TOKEN ||
  fs
    .readFileSync("../.env", "utf8")
    .split(/\r?\n/)
    .find((l) => l.startsWith("OPERATOR_TOKEN="))!
    .slice(15);

test("combined disruptions show changes, negotiation chain and termination statistics", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("Operator token").fill(token);
  await page.getByRole("button", { name: "Connect to Nexus" }).click();
  await startNewRun(page);
  await page.getByRole("button", { name: "Disruptions" }).click();
  await page.getByRole("button", { name: "Add change" }).click();
  await page.getByRole("button", { name: "Apply combined disruption" }).click();
  await expect(page.getByText("Combined disruption · 2 changes")).toBeVisible();
  await expect(page.getByText(/S1 CHIP · SUPPLY/)).toBeVisible();
  await expect(page.getByText(/R2 CONTROLLER · DEMAND/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Event chain" })).toContainText(
    "started talks",
  );
  await page.getByRole("button", { name: "Analytics", exact: true }).click();
  await expect(page.getByText("Round limit reached")).toBeVisible();
  await expect(
    page.getByText("Round limit reached").locator(".."),
  ).not.toContainText("Unavailable");
  await expect(page.getByText("Round limit rate")).toBeVisible();
  for (let day = 1; day <= 6; day++) {
    await page.getByRole("button", { name: "Step", exact: true }).click();
    await expect(
      page.getByText(`Day ${day} / 6`, { exact: true }),
    ).toBeVisible();
  }
  await page.getByRole("button", { name: "Negotiations", exact: true }).click();
  await expect(page.getByText(/Current disposition/).first()).toBeVisible();
});
test("operator journey", async ({ page }, info) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await page.getByLabel("Operator token").fill(token);
  await page.getByText("Connect to Nexus").click();
  await startNewRun(page);
  await expect(page.getByText("Live", { exact: true })).toBeVisible();
  await expect(page.getByText("Plan stable · 110 units")).toBeVisible();
  await page.screenshot({
    path: info.outputPath("overview.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Negotiations" }).click();
  await page.getByRole("button", { name: /M1 ↔ S1/ }).click();
  await expect(page.getByText("counteroffer").first()).toBeVisible();
  await page.getByRole("button", { name: /M1 ↔ L1/ }).click();
  const schedule = page.getByRole("table", { name: "Transport schedule" });
  await expect(schedule.locator("tbody tr")).toHaveCount(2);
  await expect(schedule.locator("tbody tr").first().locator("td")).toHaveText([
    "Day 2",
    "Day 4",
    "60",
  ]);
  await expect(schedule.locator("tbody tr").last().locator("td")).toHaveText([
    "Day 3",
    "Day 5",
    "50",
  ]);
  await page.getByRole("button", { name: "Network", exact: true }).click();
  await expect(
    page
      .getByRole("table", { name: "Carrier commitments" })
      .locator("tbody tr"),
  ).toHaveCount(2);
  await page.getByRole("button", { name: /Supplier 1 180/ }).click();
  await expect(page.getByText("Clear")).toBeVisible();
  await page.getByRole("button", { name: "Disruptions" }).click();
  await page.getByRole("combobox", { name: "Change" }).selectOption("DEMAND");
  await page.getByLabel("New quantity").fill("60");
  await page.getByRole("button", { name: "Apply disruption" }).click();
  await expect(page.getByText(/Value unchanged. Plan version 1/)).toBeVisible();
  await page.getByRole("combobox", { name: "Change" }).selectOption("SUPPLY");
  await page.getByLabel("New quantity").fill("60");
  const now = Date.now();
  await page.getByRole("button", { name: "Apply disruption" }).click();
  await expect(page.getByText("110 → 80 units")).toBeVisible({
    timeout: 10000,
  });
  await expect(page.getByText("Recovery chain")).toBeVisible();
  await page.getByRole("button", { name: "Analytics", exact: true }).click();
  await expect(page.getByText("10,727.50").first()).toBeVisible();
  await expect(page.getByText("1,794.60")).toBeVisible();
  expect(Date.now() - now).toBeLessThan(10000);
  console.log("Recovery and analytics ms", Date.now() - now);
  await page.screenshot({
    path: info.outputPath("analytics.png"),
    fullPage: true,
  });
  await page.getByLabel("Plan version").selectOption("1");
  await expect(page.getByText("Historical")).toBeVisible();
  await page.getByLabel("Plan version").selectOption("2");
  await page.getByRole("button", { name: "Overview" }).click();
  await expect(page.getByText("80 of 110 units")).toBeVisible();
  await page.getByRole("button", { name: "Pause" }).click();
  await page.getByRole("button", { name: "Resume" }).click();
  await page.getByRole("button", { name: "Step" }).click();
  await expect(page.getByText("Day 1 / 6")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    page.getByRole("button", { name: /Retailer 2 30/ }),
  ).toBeVisible();
  expect(
    await page
      .locator(".graph")
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  ).toBe(true);
  await page.screenshot({
    path: info.outputPath("mobile.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByText("Operator access")).toBeVisible();
  expect(errors).toEqual([]);
});

test("live updates preserve the selected historical plan", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await page.getByLabel("Operator token").fill(token);
  await page.getByRole("button", { name: "Connect to Nexus" }).click();
  await page.getByRole("button", { name: "New run" }).click();
  const name = "History " + randomUUID();
  await page.getByLabel("Scenario name").fill(name);
  await page.getByRole("button", { name: "Start simulation" }).click();
  await expect(
    page.getByLabel("Simulation").locator("option:checked"),
  ).toContainText(name);
  await expect(page.getByText("Live", { exact: true })).toBeVisible();
  const id = await page.getByLabel("Simulation").inputValue();
  const headers = {
    Authorization: "Bearer " + token,
    "Idempotency-Key": randomUUID(),
  };
  const shock = await request.post(`/api/v1/runs/${id}/disruptions`, {
    headers,
    data: {
      type: "SUPPLY_CUT",
      target: { agent: "S1", product: "CHIP" },
      new_value: 60,
      expected_version: 1,
    },
  });
  expect(shock.ok()).toBeTruthy();
  await expect(page.getByLabel("Plan version")).toHaveValue("2");
  await page.getByLabel("Plan version").selectOption("1");
  await expect(page.getByText("Historical", { exact: true })).toBeVisible();
  const step = await request.post(`/api/v1/runs/${id}/step`, {
    headers: { ...headers, "Idempotency-Key": randomUUID() },
    data: {},
  });
  expect(step.ok()).toBeTruthy();
  await expect(page.getByText("Day 1 / 6", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Plan version")).toHaveValue("1");
  await expect(page.getByText("Historical", { exact: true })).toBeVisible();
});

test("dashboard remains usable when benchmarks and connectivity fail", async ({
  page,
  context,
}) => {
  await page.route("**/api/v1/runs/*/baseline*", (route) =>
    route.fulfill({ status: 503, json: { message: "Solver unavailable" } }),
  );
  await page.goto("/");
  await page.getByLabel("Operator token").fill(token);
  await page.getByRole("button", { name: "Connect to Nexus" }).click();
  await page.getByRole("button", { name: "New run" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await startNewRun(page);
  await page.getByRole("button", { name: "Analytics", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Benchmark unavailable");
  await expect(
    page.getByRole("heading", { name: "Plan comparison" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Retry benchmark" }),
  ).toBeVisible();
  await context.setOffline(true);
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Showing the last received plan" }),
  ).toContainText("Showing the last received plan");
  await context.setOffline(false);
});

test("viewer sees quantities without commercial or negotiation details", async ({
  page,
  request,
}) => {
  const admin = { Authorization: "Bearer " + token };
  const scenario = await request.post("/api/v1/scenarios", {
    headers: { ...admin, "Idempotency-Key": randomUUID() },
    data: { name: "Viewer scenario " + randomUUID() },
  });
  expect(scenario.ok()).toBeTruthy();
  const run = await request.post("/api/v1/runs", {
    headers: { ...admin, "Idempotency-Key": randomUUID() },
    data: { scenario_id: (await scenario.json()).id },
  });
  expect(run.ok()).toBeTruthy();
  const created = await request.post("/api/v1/operators", {
    headers: { ...admin, "Idempotency-Key": randomUUID() },
    data: { name: "Viewer test " + randomUUID(), role: "viewer" },
  });
  expect(created.ok()).toBeTruthy();
  const viewer = await created.json();
  try {
    await page.goto("/");
    await page.getByLabel("Operator token").fill(viewer.token);
    await page.getByRole("button", { name: "Connect to Nexus" }).click();
    await expect(
      page.getByRole("heading", { name: "Simulation overview" }),
    ).toBeVisible();
    await expect(
      page.getByRole("columnheader", { name: "Requested" }),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "New run" })).toHaveCount(0);
    await expect(
      page.getByRole("button", { name: "Negotiations" }),
    ).toHaveCount(0);
  } finally {
    const revoked = await request.post(
      "/api/v1/operators/" + viewer.id + "/revoke",
      {
        headers: { ...admin, "Idempotency-Key": randomUUID() },
      },
    );
    expect(revoked.ok()).toBeTruthy();
  }
});
