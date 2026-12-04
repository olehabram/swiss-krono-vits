// Render the authoritative Mermaid fences using only the installed local bundle.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import { chromium } from "@playwright/test";

const require = createRequire(import.meta.url);
const root = process.cwd();
const sourcePath = path.join(root, "docs/diagrams.md");
const output = path.join(root, "docs/diagrams");
const markdown = await fs.readFile(sourcePath, "utf8");
const blocks = [...markdown.matchAll(/```mermaid\s*\r?\n([\s\S]*?)```/g)].map((match) =>
  match[1].trim(),
);
assert.equal(blocks.length, 3, "docs/diagrams.md must contain exactly three Mermaid diagrams.");
const diagrams = [
  { id: "class", title: "Class Diagram – основні сутності" },
  { id: "sequence", title: "Sequence Diagram – виконання заявки" },
  { id: "activity", title: "Activity Diagram – від чернетки до видачі" },
];
const bundle = path.join(path.dirname(require.resolve("mermaid")), "mermaid.min.js");
await fs.mkdir(output, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
  await page.route(/^https?:\/\//, (route) => route.abort());
  await page.setContent("<!doctype html><html lang='uk'><body></body></html>");
  await page.addScriptTag({ path: bundle });
  await page.evaluate(() => {
    window.mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      deterministicIds: true,
      theme: "base",
      fontFamily: "Segoe UI, Arial, sans-serif",
      themeVariables: {
        fontSize: "17px",
        primaryColor: "#f7f8fa",
        primaryTextColor: "#202b33",
        primaryBorderColor: "#8c9aa4",
        lineColor: "#506270",
        secondaryColor: "#edf4f0",
        tertiaryColor: "#fff1e4",
        noteBkgColor: "#fff5df",
        noteTextColor: "#4c432d",
        actorBkg: "#eef3f7",
        actorBorder: "#7c8e9d",
        actorTextColor: "#202b33",
        signalColor: "#465967",
        labelBoxBkgColor: "#f4f5f6",
        labelBoxBorderColor: "#a5afb7",
        labelTextColor: "#202b33",
      },
      htmlLabels: false,
      flowchart: { useMaxWidth: false, htmlLabels: false, nodeSpacing: 65, rankSpacing: 65 },
      class: { useMaxWidth: false, htmlLabels: false },
      sequence: {
        useMaxWidth: false,
        diagramMarginX: 35,
        diagramMarginY: 30,
        actorMargin: 65,
        messageMargin: 45,
        noteMargin: 15,
        wrap: true,
      },
    });
  });
  const manifest = [];
  for (let index = 0; index < diagrams.length; index += 1) {
    const diagram = diagrams[index];
    const code = blocks[index];
    const rendered = await page.evaluate(
      async ({ id, code }) => {
        await window.mermaid.parse(code);
        const { svg } = await window.mermaid.render(`diagram-${id}`, code);
        const document = new DOMParser().parseFromString(svg, "image/svg+xml");
        if (document.querySelector("parsererror")) throw new Error("Invalid rendered SVG XML");
        const element = document.documentElement;
        const viewBox = element.getAttribute("viewBox").split(/\s+/).map(Number);
        const width = Math.ceil(viewBox[2]);
        const height = Math.ceil(viewBox[3]);
        element.setAttribute("width", String(width));
        element.setAttribute("height", String(height));
        return { svg: new XMLSerializer().serializeToString(element), width, height };
      },
      { id: diagram.id, code },
    );
    await fs.writeFile(path.join(output, `${diagram.id}.svg`), rendered.svg + "\n");
    await fs.writeFile(path.join(output, `${diagram.id}.mmd`), code + "\n");
    manifest.push({ ...diagram, width: rendered.width, height: rendered.height });
  }
  await fs.writeFile(path.join(output, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
  if (process.argv.includes("--check-preview")) {
    const screenshots = path.join(root, "local/diagrams-qa");
    await fs.mkdir(screenshots, { recursive: true });
    await page.goto(pathToFileURL(path.join(output, "index.html")).href);
    await page.waitForFunction(() =>
      [...document.images].every((image) => image.complete && image.naturalWidth > 0),
    );
    for (const diagram of diagrams) {
      const section = page.locator(`#${diagram.id}`);
      const slider = section.locator("input");
      await slider.fill("100");
      await slider.dispatchEvent("input");
      assert.equal(await section.locator("output").textContent(), "100%");
      await section.screenshot({ path: path.join(screenshots, `${diagram.id}-gallery.png`) });
      await section.locator("[data-fit]").click();
    }
    await page.screenshot({ path: path.join(screenshots, "gallery.png"), fullPage: true });
  }
  console.log(
    JSON.stringify({ count: manifest.length, diagrams: manifest, browser: browser.version() }),
  );
} finally {
  await browser.close();
}
