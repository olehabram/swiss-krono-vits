// Measures user action to visible result and two animation frames, not server response alone.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { chromium, expect } from "@playwright/test";

const qa = JSON.parse((await fs.readFile("local/qa-sessions.json", "utf8")).replace(/^\uFEFF/, ""));
const baseURL = qa.base_url ?? "http://127.0.0.1:8001";
assert.equal(new URL(baseURL).hostname, "127.0.0.1");
assert.equal(new URL(baseURL).port, "8001");
assert.ok(qa.users.length >= 10, "Ten independent authenticated QA users are required.");
assert.ok(qa.pallets.length >= 100, "At least one hundred sample pallets are required.");
assert.ok(qa.pallet_count >= 10000, "The load fixture must contain 10,000 pallets.");
const browser = await chromium.launch({ channel: "chrome", headless: true });
const samples = [];
const contexts = [];

async function painted(page) {
  await page.evaluate(
    () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  );
}

function summarize(kind) {
  const values = samples
    .filter((sample) => sample.kind === kind)
    .map((sample) => sample.milliseconds)
    .sort((a, b) => a - b);
  return {
    count: values.length,
    p95_ms: values[Math.ceil(values.length * 0.95) - 1],
    max_ms: values.at(-1),
    mean_ms: values.reduce((sum, value) => sum + value, 0) / values.length,
    under_2000ms_percent: (100 * values.filter((value) => value <= 2000).length) / values.length,
  };
}

try {
  const pages = await Promise.all(
    qa.users.slice(0, 10).map(async (user) => {
      const context = await browser.newContext({
        baseURL,
        viewport: { width: 1366, height: 768 },
      });
      contexts.push(context);
      await context.addCookies([
        {
          name: "sessionid",
          value: user.session_key,
          url: baseURL,
          httpOnly: true,
          sameSite: "Lax",
        },
      ]);
      const page = await context.newPage();
      await page.goto(baseURL);
      await expect(page.getByRole("heading", { name: "Палети", exact: true })).toBeVisible();
      await painted(page);
      return page;
    }),
  );

  for (let round = 0; round < 10; round += 1) {
    await Promise.all(
      pages.map(async (page, index) => {
        const pallet = qa.pallets[round * 10 + index];
        await page.locator("input[name=q]").fill(pallet.number);
        let start = performance.now();
        await page.getByRole("button", { name: "Знайти палети" }).click();
        const result = page.getByRole("link", { name: `№${pallet.number}`, exact: true });
        await expect(result).toBeVisible();
        await painted(page);
        samples.push({
          kind: "search",
          user: index + 1,
          round,
          milliseconds: performance.now() - start,
        });

        start = performance.now();
        await result.click();
        await expect(page.locator("h1")).toContainText(`Палета №${pallet.number}`);
        await expect(page.locator(".location-feature")).toBeVisible();
        await painted(page);
        samples.push({
          kind: "detail",
          user: index + 1,
          round,
          milliseconds: performance.now() - start,
        });
        await page.goto(baseURL);
      }),
    );
  }

  const report = {
    base_url: baseURL,
    browser: `Chrome ${browser.version()}`,
    browser_mode: "headless",
    viewport: "1366x768",
    operating_system: `${os.type()} ${os.release()} ${os.arch()}`,
    cpu: os.cpus()[0]?.model,
    logical_cpu_count: os.cpus().length,
    memory_gib: Math.round((os.totalmem() / 1024 ** 3) * 10) / 10,
    pallet_count: qa.pallet_count,
    concurrent_users: 10,
    method: "Before click to visible expected result plus two requestAnimationFrame callbacks",
    limitation:
      "Local loopback and headless rendering; not a physical-display or LAN latency measurement",
    search: summarize("search"),
    detail: summarize("detail"),
    samples,
  };
  assert.equal(report.search.count, 100);
  assert.equal(report.detail.count, 100);
  report.target_met =
    report.search.under_2000ms_percent >= 95 && report.detail.under_2000ms_percent >= 95;
  await fs.mkdir("local/browser-qa", { recursive: true });
  await fs.writeFile(
    path.join("local/browser-qa", "benchmark.json"),
    JSON.stringify(report, null, 2) + "\n",
  );
  const { samples: _samples, ...summary } = report;
  console.log(JSON.stringify(summary));
} finally {
  for (const context of contexts) await context.close();
  await browser.close();
}
