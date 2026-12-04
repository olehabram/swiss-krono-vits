// Run only against the disposable QA database prepared by `prepare_qa`.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { chromium, expect } from "@playwright/test";

const root = process.cwd();
const qa = JSON.parse(
  (await fs.readFile(path.join(root, "local/qa-sessions.json"), "utf8")).replace(/^\uFEFF/, ""),
);
const baseURL = qa.base_url ?? "http://127.0.0.1:8001";
assert.equal(new URL(baseURL).hostname, "127.0.0.1");
assert.equal(
  new URL(baseURL).port,
  "8001",
  "QA must not modify the ordinary application database.",
);
const output = path.join(root, "local/browser-qa");
await fs.mkdir(output, { recursive: true });
const results = [];

async function noOverflow(page) {
  const size = await page.evaluate(() => ({
    viewport: window.innerWidth,
    content: document.documentElement.scrollWidth,
  }));
  assert.ok(size.content <= size.viewport, `Horizontal page overflow: ${JSON.stringify(size)}`);
}

async function submit(page, name, expectedPath) {
  await page.getByRole("button", { name, exact: true }).click();
  if (expectedPath) await expect(page).toHaveURL(new RegExp(expectedPath));
  await expect(page.locator(".notice-error")).toHaveCount(0);
  await noOverflow(page);
}

async function roleContext(browser, role) {
  const context = await browser.newContext({ baseURL, viewport: { width: 1366, height: 768 } });
  if (qa.credentials?.[role]) {
    const page = await context.newPage();
    await page.goto(`${baseURL}/accounts/login/`);
    await page.locator("input[name=username]").fill(qa.credentials[role].username);
    await page.locator("input[name=password]").fill(qa.credentials[role].password);
    await page.getByRole("button", { name: "Увійти в систему" }).click();
    await expect(page.getByRole("heading", { name: "Палети", exact: true })).toBeVisible();
    await page.close();
  } else {
    await context.addCookies([
      { name: "sessionid", value: qa.roles[role], url: baseURL, httpOnly: true, sameSite: "Lax" },
    ]);
  }
  return context;
}

for (const channel of ["chrome", "msedge"]) {
  const result = { channel, passed: false, steps: [], errors: [] };
  let browser;
  try {
    browser = await chromium.launch({ channel, headless: true });
    result.version = browser.version();
    const anonymous = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    const loginPage = await anonymous.newPage();
    await loginPage.goto(`${baseURL}/accounts/login/`);
    await expect(loginPage.getByRole("heading", { name: "Вхід у систему" })).toBeVisible();
    await noOverflow(loginPage);
    await loginPage.screenshot({ path: path.join(output, `${channel}-login.png`), fullPage: true });
    if (qa.credentials?.lab) {
      await loginPage.locator("input[name=username]").fill(qa.credentials.lab.username);
      await loginPage.locator("input[name=password]").fill(qa.credentials.lab.password);
      await loginPage.getByRole("button", { name: "Увійти в систему" }).click();
      await expect(loginPage.getByRole("heading", { name: "Палети", exact: true })).toBeVisible();
      result.steps.push("Actual login with local random QA credentials");
    }
    await anonymous.close();
    result.steps.push("Login screen at 1366×768");

    const labContext = await roleContext(browser, "lab");
    const driverContext = await roleContext(browser, "driver");
    const operatorContext = await roleContext(browser, "operator");
    const lab = await labContext.newPage();
    const driver = await driverContext.newPage();
    const operator = await operatorContext.newPage();
    for (const page of [lab, driver, operator]) {
      page.on("pageerror", (error) => result.errors.push(error.message));
    }

    const number = `QA-${channel.toUpperCase()}-${Date.now()}`;
    await lab.goto(baseURL);
    await expect(lab.getByRole("heading", { name: "Палети", exact: true })).toBeVisible();
    await lab.screenshot({ path: path.join(output, `${channel}-pallets.png`), fullPage: false });
    await lab.getByRole("link", { name: "Нова палета" }).click();
    await lab.getByLabel("Номер палети", { exact: false }).fill(number);
    await lab.getByLabel("Папір / код декору", { exact: false }).fill("Навчальний декор QA 101");
    await lab.getByLabel("Виробниче позначення", { exact: false }).selectOption("bottom");
    await lab.getByLabel("Кількість аркушів", { exact: false }).fill("1250");
    await noOverflow(lab);
    await submit(lab, "Створити чернетку", "/pallets/\\d+/$");
    const palletPath = new URL(lab.url()).pathname;
    await expect(lab.locator("h1 .badge")).toHaveText("Чернетка");
    result.pallet_number = number;
    result.steps.push("Create minimal draft");

    await lab.getByRole("link", { name: "Перегляд і друк бірки" }).click();
    await expect(lab.locator(".draft-banner")).toHaveText("Чернетка – не для видачі");
    await lab.goto(`${baseURL}${palletPath}edit/`);
    for (const [name, value] of Object.entries({
      grammage: "80",
      line_speed: "25",
      saturation: "52",
      moisture: "6.5",
      resin: "42",
      bstage: "3.2",
      production_operator: "Навчальний оператор",
    })) {
      await lab.locator(`[name="${name}"]`).fill(value);
    }
    await submit(lab, "Зберегти зміни", "/pallets/\\d+/$");
    await lab.getByRole("link", { name: "Підтвердити аналізи", exact: true }).click();
    await submit(lab, "Підтвердити аналізи", "/pallets/\\d+/$");
    await expect(lab.locator("h1 .badge")).toHaveText("Чернетка");
    result.steps.push("Enter and separately confirm laboratory results");

    await lab.getByRole("link", { name: "Перегляд і друк бірки" }).click();
    await expect(lab.locator(".draft-banner")).toHaveCount(0);
    await expect(lab.locator(".pallet-label")).toContainText(number);
    await noOverflow(lab);
    assert.ok(
      await lab.locator(".label-identity h2").evaluate((element) => {
        return element.scrollWidth <= element.clientWidth;
      }),
      "The pallet number must stay within the label border.",
    );
    await lab.emulateMedia({ media: "print" });
    await expect(lab.locator(".sidebar")).toBeHidden();
    await expect(lab.locator(".topbar")).toBeHidden();
    await expect(lab.locator(".pallet-label")).toBeVisible();
    await lab.pdf({
      path: path.join(output, `${channel}-label.pdf`),
      preferCSSPageSize: true,
      printBackground: true,
    });
    await lab.screenshot({ path: path.join(output, `${channel}-label.png`), fullPage: true });
    await lab.emulateMedia({ media: "screen" });
    await lab.goto(`${baseURL}${palletPath}`);
    await expect(lab.locator("h1 .badge")).toHaveText("Чернетка");
    await lab.getByRole("link", { name: "Підтвердити фізичну бірку", exact: true }).click();
    await submit(lab, "Підтвердити бірку", "/pallets/\\d+/$");
    await expect(lab.locator("h1 .badge")).toHaveText("Готова до приймання");
    result.steps.push("Final label; print CSS/PDF; separate physical-label confirmation");

    await driver.goto(`${baseURL}${palletPath}`);
    await driver.getByRole("link", { name: "Прийняти в тимчасову зону" }).click();
    await submit(driver, "Прийняти в тимчасову зону", "/pallets/\\d+/$");
    await expect(driver.locator("h1 .badge")).toHaveText("На складі");
    await driver.getByRole("link", { name: "Розмістити / перемістити" }).click();
    const slot = driver.locator("select[name=location] option").filter({ hasText: "10B" });
    const slotValue = await slot.first().getAttribute("value");
    assert.ok(slotValue, "QA fixture needs a free 10B slot.");
    await driver.locator("select[name=location]").selectOption(slotValue);
    await driver.locator("textarea[name=note]").fill("Навчальна перевірка браузера");
    await submit(driver, "Зберегти переміщення", "/pallets/\\d+/$");
    await expect(driver.locator(".location-feature")).toContainText("10B");
    await driver.getByRole("link", { name: "Зафіксувати переворот «низу»" }).click();
    await submit(driver, "Зафіксувати переворот", "/pallets/\\d+/$");
    await expect(driver.locator(".location-feature")).toContainText("10B");
    await driver.screenshot({ path: path.join(output, `${channel}-card.png`), fullPage: true });
    result.steps.push("Receive, place in 10B, record bottom flip without movement");

    await operator.goto(`${baseURL}${palletPath}`);
    await operator.getByRole("link", { name: "Замовити палету", exact: true }).click();
    const lineValue = await operator
      .locator("select[name=line] option")
      .nth(1)
      .getAttribute("value");
    await operator.locator("select[name=line]").selectOption(lineValue);
    await submit(operator, "Створити заявку", "/pallets/\\d+/$");
    await driver.goto(`${baseURL}${palletPath}`);
    await driver.getByRole("link", { name: /^Виконати заявку №/ }).click();
    await submit(driver, "Видати палету й виконати заявку", "/requests/$");
    await driver.goto(`${baseURL}${palletPath}`);
    await expect(driver.locator("h1 .badge")).toHaveText("Видана");
    await expect(driver.locator(".timeline")).toContainText("Видача");
    await operator.goto(`${baseURL}/requests/?status=fulfilled`);
    await expect(operator.getByRole("link", { name: `№${number}`, exact: true })).toBeVisible();
    await noOverflow(operator);
    await operator.screenshot({
      path: path.join(output, `${channel}-requests.png`),
      fullPage: false,
    });
    result.steps.push("Create request; fulfill; verify issued pallet and fulfilled request");

    await driver.goto(`${baseURL}/stock/?q=${encodeURIComponent(number)}`);
    await expect(driver.getByRole("heading", { name: "Палет не знайдено" })).toBeVisible();
    await lab.goto(`${baseURL}/?q=${encodeURIComponent(number)}`);
    await expect(lab.getByRole("link", { name: `№${number}`, exact: true })).toBeVisible();
    await noOverflow(lab);
    await lab.getByRole("button", { name: "Вийти з облікового запису" }).click();
    await expect(lab.getByRole("heading", { name: "Вхід у систему" })).toBeVisible();
    result.steps.push("Search; stock excludes issued pallet; logout");
    assert.equal(result.errors.length, 0, "Unexpected JavaScript errors");
    result.passed = true;
  } catch (error) {
    result.error = error.stack ?? String(error);
    for (const credentials of Object.values(qa.credentials ?? {})) {
      result.error = result.error.replaceAll(credentials.password, "[redacted]");
    }
  } finally {
    await browser?.close();
    results.push(result);
    await fs.writeFile(
      path.join(output, "results.json"),
      JSON.stringify({ base_url: baseURL, viewport: "1366x768", results }, null, 2) + "\n",
    );
    console.log(JSON.stringify(result));
  }
}
if (results.some((result) => !result.passed)) process.exitCode = 1;
