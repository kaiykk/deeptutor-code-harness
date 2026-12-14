import { test, expect, type Locator } from "@playwright/test";
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(__dirname, "../..");
const directory = "artifacts/stage1_ui";
const api = "/api/code-harness/eval-lab/";
const banner = "CONTRACT PREVIEW · SCHEMA SAMPLE — NOT REAL BENCHMARK DATA";

test("The workspace route contains no fixture imports or sample IDs", () => {
  const route = resolve(
    root,
    "upstream/deeptutor/web/app/(workspace)/eval-lab",
  );
  for (const file of readdirSync(route, { recursive: true })) {
    if (/\.tsx?$/.test(file)) {
      expect(readFileSync(resolve(route, file), "utf8")).not.toMatch(
        /fixtures\/|contract_preview\/|FIXTURE_|(?:import|from|require)\s*\(?\s*["'][^"']+\.jsonl?["']/,
      );
    }
  }
});

test("Gate 1 · workspace navigation, HTTP isolation and all four lab views", async ({
  page,
  browser,
}) => {
  const errors: string[] = [],
    exceptions: string[] = [],
    clicks: string[] = [],
    urls: string[] = [],
    screenshots: string[] = [];
  const requests: {
    url: string;
    status: number;
    mode: string;
    preview: boolean;
  }[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", (e) => exceptions.push(e.message));
  page.on("response", (r) => {
    const url = new URL(r.url());
    if (url.pathname.startsWith(api)) {
      const h = r.headers();
      requests.push({
        url: r.url(),
        status: r.status(),
        mode: h["x-codetutor-data-mode"],
        preview: h["x-codetutor-contract-preview"] === "true",
      });
    }
  });
  const button = (name: string | RegExp) =>
    page.getByRole("button", { name, exact: typeof name === "string" });
  const mark = page.getByText(banner, { exact: true });
  const panel = page.getByRole("tabpanel").filter({ has: page.locator("h1") });
  const click = async (target: Locator, description: string) => {
    await target.click();
    clicks.push(description);
  };
  const tab = async (name: string) => {
    await click(page.getByRole("tab", { name, exact: true }), name);
    await expect(mark).toBeVisible();
  };
  const choose = async (label: string, value: string) => {
    await page.getByRole("combobox", { name: label }).selectOption(value);
    clicks.push(label + " → " + (value || "all"));
  };
  const capture = async (name: string) => {
    if (!name.startsWith("01")) await expect(mark).toBeInViewport();
    await page.evaluate(() => document.fonts.ready.then(() => true));
    await expect(page.getByLabel("Loading report")).toHaveCount(0);
    const file = directory + "/" + name + ".png";
    await page.screenshot({
      path: resolve(root, file),
      animations: "disabled",
    });
    screenshots.push(file);
  };
  mkdirSync(resolve(root, directory), { recursive: true });
  await page.goto("/chat");
  urls.push(page.url());
  const promo = page.getByRole("region", { name: /ModelGo/ });
  if (await promo.isVisible()) await promo.getByRole("button").first().click();
  await click(
    page.getByRole("link", { name: "Eval & Trace Lab", exact: true }),
    "Chat sidebar → Eval & Trace Lab",
  );
  await expect(page).toHaveURL(
    (url) => url.pathname === "/eval-lab" && !url.searchParams.has("mode"),
  );
  urls.push(page.url());
  await expect(panel).toContainText("PENDING_RUN");
  await expect(mark).toHaveCount(0);
  await expect(panel).not.toContainText("FIXTURE_");
  if (await promo.isVisible()) await promo.getByRole("button").first().click();
  await capture("01_real_pending");
  await click(button("Inspect contract preview"), "Inspect contract preview");
  await expect(page).toHaveURL(/mode=preview/);
  urls.push(page.url());
  await expect(mark).toBeVisible();
  await expect(page.getByRole("table")).toContainText("Self-evolution");
  await click(button("Holdout"), "Holdout");
  await expect(panel).toContainText("FIXTURE_CEDAR · holdout");
  await click(button("C2"), "Category C2");
  await expect(panel).toContainText("holdout · C2");
  await click(button("P95 Latency (ms)"), "Pareto → latency");
  await button("B3 Self-evolution").hover();
  await expect(panel.getByRole("tooltip")).toContainText("1140 ms");
  clicks.push("Hover B3");
  await click(button("Cost (USD)"), "Pareto → cost");
  await click(button("Dev"), "Dev");
  await expect(panel).toContainText("dev · C2");
  await click(button("ALL"), "Category ALL");
  await expect(panel).toContainText("dev · ALL");
  await capture("02_overview_ablation");
  await tab("Traces");
  await choose("All routes", "FAST_SINGLE_HOP");
  await expect(button(/FIXTURE_TRACE_/)).toHaveCount(2);
  await choose("All categories", "C1");
  await expect(button(/FIXTURE_TRACE_/)).toHaveCount(1);
  await choose("All executors", "dsh");
  await expect(panel).toContainText("No matching traces");
  await choose("All executors", "deepseek_api");
  await expect(button(/FIXTURE_TRACE_2/)).toBeVisible();
  await choose("All routes", "");
  await choose("All categories", "");
  await choose("All results", "Fail");
  await expect(button(/FIXTURE_TRACE_/)).toHaveCount(3);
  await click(button(/FIXTURE_TRACE_2/), "Trace 2");
  await click(button("Select double"), "Select double on failed citation");
  await expect(panel.locator("[data-highlighted=true]")).toContainText(
    "triple",
  );
  await expect(
    panel.locator("[data-highlighted=true] [aria-label=failed]"),
  ).toHaveCount(1);
  await choose("All results", "");
  await click(button(/FIXTURE_TRACE_5/), "Trace 5");
  await click(button("Select double"), "Select double on verified citation");
  await expect(panel.locator("[data-highlighted=true]")).toContainText(
    "def double",
  );
  await expect(
    panel.locator("[data-highlighted=true] [aria-label=verified]"),
  ).toHaveCount(3);
  await button("Select double").blur();
  await expect(button("Select double")).toHaveAttribute("aria-pressed", "true");
  await capture("03_trace_graph_detail");
  await tab("Evolution");
  await click(button("Round 3"), "Round 3");
  await expect(panel).toContainText("max_reads");
  await click(button(/REJECTED_OVERFIT/), "REJECTED_OVERFIT");
  await expect(panel).toContainText("+ min_confidence: 0.9");
  await capture("04_evolution_diff");
  await click(
    button(/Inspect Trace/).nth(1),
    "Pinned failure → Inspect Trace 2",
  );
  await expect(button(/FIXTURE_TRACE_2/)).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await tab("Batch");
  await choose("All statuses", "QUARANTINED");
  await expect(page.getByRole("row")).toHaveCount(2);
  await expect(page.getByRole("table")).toContainText("FIXTURE_OAK");
  await choose("All statuses", "");
  const search = page.getByRole("searchbox", { name: "Search repositories" });
  await search.fill("maple");
  await expect(page.getByRole("row")).toHaveCount(2);
  await expect(page.getByRole("table")).toContainText("FIXTURE_MAPLE");
  clicks.push("Search maple");
  await search.clear();
  await search.blur();
  await expect(page.getByRole("row")).toHaveCount(4);
  await capture("05_batch_monitor");
  await click(button("All Repositories"), "Open repository switcher");
  await click(button(/FIXTURE_CEDAR holdout/), "Repository → CEDAR");
  await expect(page.getByRole("row")).toHaveCount(2);
  await tab("Traces");
  await expect(panel).toContainText("Holdout is aggregate-only");
  await tab("Overview");
  await expect(panel).toContainText("FIXTURE_CEDAR · holdout");
  await click(button("FIXTURE_CEDAR"), "Reopen repository switcher");
  await capture("06_repo_workspace_switcher");
  await click(button(/FIXTURE_MAPLE dev/), "Repository → MAPLE");
  await expect(panel).toContainText("FIXTURE_MAPLE · dev");
  await click(button("FIXTURE_MAPLE"), "Switch repository");
  await click(
    button(/FIXTURE_OAK dev/),
    "Quarantined repository → empty selection",
  );
  await expect(panel).toContainText("No results for this repository");
  await expect(panel).not.toContainText("PENDING_RUN");
  await click(button("REAL DATA"), "Return to real data");
  await expect(page).toHaveURL(/mode=real/);
  urls.push(page.url());
  await expect(panel).toContainText("PENDING_RUN");
  await expect(mark).toHaveCount(0);
  await expect(panel).not.toContainText("FIXTURE_");
  // DeepTutor keeps workspace streams open. Wait for the reports themselves.
  for (const view of ["Traces", "Evolution", "Batch", "Overview"]) {
    await click(
      page.getByRole("tab", { name: view, exact: true }),
      "Real → " + view,
    );
    await expect(panel).toContainText("PENDING_RUN");
    await expect(panel).not.toContainText("FIXTURE_");
    await expect(mark).toHaveCount(0);
  }
  expect(errors).toEqual([]);
  expect(exceptions).toEqual([]);
  for (const r of requests) {
    const url = new URL(r.url);
    const empty =
      url.pathname === api + "summary" &&
      url.searchParams.get("repo_id") === "FIXTURE_OAK";
    expect(r.status).toBe(empty ? 204 : 200);
    expect(r.mode).toBe(new URL(r.url).searchParams.get("mode"));
    expect(r.preview).toBe(r.mode === "preview");
  }
  for (const name of ["summary", "batch", "traces", "evolution"]) {
    expect(
      requests.some((r) => r.preview && new URL(r.url).pathname === api + name),
    ).toBeTruthy();
    expect(
      requests.some(
        (r) => r.mode === "real" && new URL(r.url).pathname === api + name,
      ),
    ).toBeTruthy();
  }
  writeFileSync(
    resolve(root, directory, "browser_verification.json"),
    JSON.stringify(
      {
        browser: browser.version(),
        viewport: page.viewportSize(),
        urls,
        clicks,
        requests,
        console_errors: errors.length,
        page_errors: exceptions.length,
        screenshots,
      },
      null,
      2,
    ) + "\n",
  );
});

test("Loading and retry keep mismatched responses off the page", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", (error) => errors.push(error.message));
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  // Delay the actual response and remove only its provenance header once.
  await page.route(
    "**/eval-lab/summary?*",
    async (route) => {
      const response = await route.fetch();
      await pending;
      const headers = response.headers();
      delete headers["x-codetutor-contract-preview"];
      await route.fulfill({ response, headers });
    },
    { times: 1 },
  );
  await page.goto("/eval-lab?mode=preview");
  await expect(page.getByLabel("Loading report")).toBeVisible();
  await expect(page.getByText(banner)).toBeVisible();
  release();
  await expect(page.getByText("Couldn’t load this report")).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("table")).toContainText("Self-evolution");
  await expect(page.getByText(banner)).toBeInViewport();
  expect(errors).toEqual([]);
});
