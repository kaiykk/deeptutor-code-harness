import { test, expect, type Locator } from "@playwright/test";
import {
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  writeFileSync,
} from "node:fs";
import { resolve } from "node:path";
import type {
  BatchSummary,
  EvalSummary,
  EvolutionHistory,
  TraceRecord,
} from "../../contracts/eval.types";

const root = resolve(__dirname, "../..");
const reportPath = (name: string) => resolve(root, "reports", name);
const hasReports = [
  "summary.json",
  "evolution.json",
  "batch.json",
  "traces.jsonl",
].some((name) => existsSync(reportPath(name)));
const directory = hasReports ? ".cache/stage3b/preview" : "artifacts/stage1_ui";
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
  const expectReal = async (view: string) => {
    if (hasReports) {
      const content: Record<string, string> = {
        Overview: "Self-evolution",
        Traces: "Citation verification",
        Evolution: "Candidate proposals",
        Batch: "Run budget",
      };
      await expect(panel).toContainText(content[view]);
      await expect(panel).not.toContainText("PENDING_RUN");
    } else {
      await expect(panel).toContainText("PENDING_RUN");
    }
  };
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
  await expectReal("Overview");
  await expect(mark).toHaveCount(0);
  await expect(panel).not.toContainText("FIXTURE_");
  if (await promo.isVisible()) await promo.getByRole("button").first().click();
  await capture(hasReports ? "01_real_overview" : "01_real_pending");
  await click(
    button(hasReports ? "CONTRACT PREVIEW" : "Inspect contract preview"),
    "Inspect contract preview",
  );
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
  await expectReal("Overview");
  await expect(mark).toHaveCount(0);
  await expect(panel).not.toContainText("FIXTURE_");
  // DeepTutor keeps workspace streams open. Wait for the reports themselves.
  for (const view of ["Traces", "Evolution", "Batch", "Overview"]) {
    await click(
      page.getByRole("tab", { name: view, exact: true }),
      "Real → " + view,
    );
    await expectReal(view);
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

// Any partial report set must fail here. Never substitute preview or an empty state.
if (hasReports) {
  test("Gate 3 · default REAL DATA matches the four published reports", async ({
    page,
    browser,
  }) => {
    const read = (name: string) => readFileSync(reportPath(name), "utf8");
    const summary: EvalSummary = JSON.parse(read("summary.json"));
    const evolution: EvolutionHistory = JSON.parse(read("evolution.json"));
    const batch: BatchSummary = JSON.parse(read("batch.json"));
    const traces: TraceRecord[] = read("traces.jsonl")
      .trim()
      .split("\n")
      .map((line) => JSON.parse(line));
    expect(traces).toHaveLength(315);
    expect(traces.every((t) => t.split === "dev")).toBeTruthy();
    expect(evolution.proposals).toHaveLength(3);
    expect(batch.counts.DONE).toBe(2);
    for (const record of [summary, evolution, batch, ...traces]) {
      expect(record.mode).toBe("real");
      expect(record.is_contract_preview).toBe(false);
      expect(record.run_id).toBe(summary.run_id);
    }
    const dir = "artifacts/stage3_ui";
    const screenshots: string[] = [];
    const requests: {
      name: string;
      status: number;
      mode: string;
      preview: boolean;
    }[] = [];
    const faults = {
      console_errors: 0,
      page_errors: 0,
      http_errors: 0,
      failed_requests: 0,
    };
    page.on("console", (msg) => {
      if (msg.type() === "error") faults.console_errors++;
    });
    page.on("pageerror", () => faults.page_errors++);
    page.on("requestfailed", () => faults.failed_requests++);
    page.on("response", (r) => {
      if (r.status() >= 400) faults.http_errors++;
      const path = new URL(r.url()).pathname;
      if (!path.startsWith(api) || path === api + "health") return;
      const h = r.headers();
      requests.push({
        name: path.slice(api.length),
        status: r.status(),
        mode: h["x-codetutor-data-mode"],
        preview: h["x-codetutor-contract-preview"] === "true",
      });
    });
    const button = (name: string | RegExp) =>
      page.getByRole("button", { name, exact: typeof name === "string" });
    const tab = (name: string) =>
      page.getByRole("tab", { name, exact: true }).click();
    const panel = page
      .getByRole("tabpanel")
      .filter({ has: page.locator("h1") });
    const capture = async (name: string) => {
      await expect(button("REAL DATA")).toHaveAttribute("aria-pressed", "true");
      await expect(button("REAL DATA")).toBeInViewport();
      await expect(page.getByLabel("Loading report")).toHaveCount(0);
      await expect(page.locator("body")).not.toContainText(
        /FIXTURE_|PENDING_RUN|NOT REAL BENCHMARK DATA/,
      );
      await page.evaluate(() => document.fonts.ready.then(() => true));
      await page.mouse.move(0, 0);
      const file = dir + "/" + name + ".png";
      await page.screenshot({
        path: resolve(root, file),
        animations: "disabled",
      });
      screenshots.push(file);
    };
    mkdirSync(resolve(root, dir), { recursive: true });
    expect(page.viewportSize()).toEqual({ width: 1440, height: 900 });
    await page.goto("/eval-lab");
    const url = page.url();
    expect(new URL(url).search).toBe("");
    await expect(panel.getByRole("table")).toContainText("Self-evolution");
    const promo = page.getByRole("region", { name: /ModelGo/ });
    if (await promo.isVisible())
      await promo.getByRole("button").first().click();
    for (const split of ["dev", "holdout"]) {
      if (split === "holdout") await button("Holdout").click();
      const g = summary.groups.find(
        (g) => g.split === split && g.category === "ALL",
      )!;
      await expect(panel).toContainText(g.repo_id + " · " + split);
      for (const id of ["B0", "B1", "B2", "B3"] as const) {
        const row = panel
          .locator("tbody tr")
          .filter({ has: page.locator("td:first-child b", { hasText: id }) });
        const score = row.locator("td").nth(1);
        await expect(score).toContainText(
          g[id].mean.toLocaleString("en-US", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 10,
          }),
        );
        await expect(score).toContainText("± " + g[id].std);
        if (id !== "B0") {
          const p = g[id].paired;
          await expect(row.locator("td").nth(3).locator("b")).toHaveText(
            [p.win, p.tie, p.loss].map(String),
          );
        }
      }
      if (split === "dev") await capture("01_overview");
    }
    await button("Dev").click();
    await expect(panel).toContainText("dev · ALL");
    await tab("Traces");
    const detail = page.getByRole("region", { name: "Trace details" });
    await expect(detail).toContainText(traces[0].trace_id);
    await expect(panel.locator("button[aria-pressed] code")).toHaveCount(
      traces.length,
    );
    await capture("02_trace_inspector");
    const match = (t: TraceRecord) =>
      t.graph.nodes.findIndex((n) =>
        t.citations.some(
          (c) =>
            c.symbol === n.symbol &&
            c.file_path === n.file_path &&
            c.start_line <= n.end_line &&
            c.end_line >= n.start_line,
        ),
      );
    const t = traces
      .filter((t) => t.trace_id.includes("-final-B2-") && match(t) >= 0)
      .sort((a, b) => a.answer.length - b.answer.length)[0];
    expect(t).toBeDefined();
    await button(new RegExp(t.trace_id)).click();
    await expect(detail).toContainText(t.trace_id);
    await page
      .locator('svg[aria-label="Code subgraph"] g[role=button]')
      .nth(match(t))
      .click();
    const citation = detail
      .locator("[data-highlighted=true]")
      .filter({ hasText: t.graph.nodes[match(t)].symbol })
      .first();
    await citation.scrollIntoViewIfNeeded();
    await expect(citation).toBeInViewport();
    await expect(citation.locator("[aria-label=verified]")).toHaveCount(3);
    await capture("03_trace_expanded");
    await tab("Evolution");
    await expect(panel).toContainText(evolution.run_id);
    for (const p of evolution.proposals)
      await expect(button(new RegExp(p.proposal_id))).toContainText(p.status);
    await capture("04_evolution");
    await tab("Batch");
    for (const repo of batch.repos) {
      const row = page.getByRole("row").filter({ hasText: repo.repo_id });
      await expect(row).toContainText(repo.commit_sha.slice(0, 8));
      await expect(row).toContainText("DONE");
    }
    await expect(
      page.getByRole("progressbar", { name: "Budget used" }),
    ).toHaveAttribute("value", String(batch.budget_used_usd));
    await capture("05_batch");
    for (const name of ["summary", "traces", "evolution", "batch"])
      expect(requests.some((r) => r.name === name)).toBeTruthy();
    expect(
      requests.every(
        (r) => r.mode === "real" && !r.preview && r.status === 200,
      ),
    ).toBeTruthy();
    expect(Object.values(faults)).toEqual([0, 0, 0, 0]);
    writeFileSync(
      resolve(root, dir, "browser_verification.json"),
      JSON.stringify(
        {
          run_id: summary.run_id,
          viewport: page.viewportSize(),
          url,
          ...faults,
          requests,
          screenshots,
          browser: browser.version(),
          expanded_trace_id: t.trace_id,
          dev_traces: traces.length,
          checked_proposals: evolution.proposals.map((p) => p.proposal_id),
          splits: ["dev", "holdout"],
        },
        null,
        2,
      ) + "\n",
    );
  });
}
