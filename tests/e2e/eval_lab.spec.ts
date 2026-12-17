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

import {
  labelOf,
  money,
  score,
  seconds,
  stage,
  traceLabel,
  nodeType,
} from "../../upstream/deeptutor/web/app/(workspace)/eval-lab/presentation";

test("Chinese formatters preserve the value scale and hide long IDs", () => {
  expect(score(0.608556)).toBe("0.6086");
  expect(score(0.009576)).toBe("0.0096");
  expect(score(1)).toBe("1.0000");
  expect(money(0.00041998)).toBe("$0.00042");
  expect(money(0.97481904)).toBe("$0.9748");
  expect(seconds(3982.7)).toBe("3.98 s");
  const id = "golden-" + "f".repeat(32) + "-trial2-B3-case-005-3";
  expect(
    traceLabel({ trace_id: id, sample_id: "case-005", baseline: "B3" }),
  ).toBe("case-005 · B3 · 第 3 遍");
  expect(stage(id)).toBe("候选 2");
  expect(stage(id.replace("trial2", "final"))).toBe("最终评测");
});

test("Graph node semantics cover documented source and configuration extensions", () => {
  const icons = new Set();
  for (const [label, suffixes] of [
    ["代码符号", "py ts tsx js jsx go rs"],
    ["文档段落", "md txt"],
    ["配置项", "yaml yml json toml"],
    ["文件", "bin"],
  ]) {
    for (const suffix of suffixes.split(" ")) {
      const result = nodeType("src.v1/Example." + suffix.toUpperCase());
      expect(result.label).toBe(label);
      icons.add(result.Icon);
    }
  }
  expect(icons.size).toBe(4);
  expect(
    ["DIRECT_CALLS", "IMPORTS", "DOC_MENTIONS", "REGISTRY_EVENT_LINK"].map(
      labelOf,
    ),
  ).toEqual(["直接调用", "导入依赖", "文档提及", "事件注册"]);
});

const root = resolve(__dirname, "../..");
const reportPath = (name: string) => resolve(root, "reports", name);
const hasReports = [
  "summary.json",
  "evolution.json",
  "batch.json",
  "traces.jsonl",
].some((name) => existsSync(reportPath(name)));
const directory = hasReports ? ".cache/s3p5/preview" : ".cache/s3p5/empty";
const api = "/api/code-harness/eval-lab/";
const banner = "契约预览 · 仅展示契约样例，非真实评测数据";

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
    failures: string[] = [],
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
  page.on("requestfailed", (r) => failures.push(new URL(r.url()).pathname));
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
        总览与帕累托: "消融对照表",
        轨迹与引用检验: "轨迹列表",
        自进化与失例复盘: "候选策略",
        批处理监控: "运行预算",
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
    await expect(page.getByLabel("正在加载报告")).toHaveCount(0);
    clicks.push(label + " → " + (value || "all"));
  };
  const capture = async (name: string) => {
    if (!name.startsWith("01")) await expect(mark).toBeInViewport();
    await page.evaluate(() => document.fonts.ready.then(() => true));
    await expect(page.getByLabel("正在加载报告")).toHaveCount(0);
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
  await click(
    page.getByRole("link", { name: "评测与轨迹实验室", exact: true }),
    "Chat sidebar → 评测与轨迹实验室",
  );
  await expect(page).toHaveURL(
    (url) => url.pathname === "/eval-lab" && !url.searchParams.has("mode"),
  );
  urls.push(page.url());
  await expectReal("总览与帕累托");
  await expect(mark).toHaveCount(0);
  await expect(panel).not.toContainText("FIXTURE_");
  await expect(promo).toHaveCount(0);
  await capture(hasReports ? "01_real_overview" : "01_real_pending");
  await click(button(hasReports ? "契约预览" : "查看契约预览"), "查看契约预览");
  await expect(page).toHaveURL(/mode=preview/);
  urls.push(page.url());
  await expect(mark).toBeVisible();
  await expect(promo).toHaveCount(0);
  await expect(page.getByLabel("评测配置")).toHaveCount(0);
  await expect(page.getByRole("table")).toContainText("自进化");
  await click(button("盲测集"), "盲测集");
  await expect(panel).toContainText("FIXTURE_CEDAR · 盲测集");
  await click(button("C2"), "Category C2");
  await expect(panel).toContainText("盲测集 · C2");
  await click(button("P95 延迟（秒）"), "Pareto → latency");
  await button("B3 自进化").hover();
  await expect(panel.getByRole("tooltip")).toContainText("1.14 s");
  clicks.push("Hover B3");
  await click(button("成本（美元）"), "Pareto → cost");
  await click(button("开发集"), "开发集");
  await expect(panel).toContainText("开发集 · C2");
  await click(button("全部"), "Category ALL");
  await expect(panel).toContainText("开发集 · 全部");
  await capture("02_overview_ablation");
  await tab("轨迹与引用检验");
  await expect(button(/FIXTURE_SAMPLE_/)).toHaveCount(5);
  await choose("全部路由", "FAST_SINGLE_HOP");
  await expect(button(/FIXTURE_SAMPLE_/)).toHaveCount(2);
  await choose("全部题型", "C1");
  await expect(button(/FIXTURE_SAMPLE_/)).toHaveCount(1);
  await choose("全部执行器", "dsh");
  await expect(panel).toContainText("没有匹配的轨迹");
  await choose("全部执行器", "deepseek_api");
  await expect(button(/FIXTURE_SAMPLE_2/)).toBeVisible();
  await choose("全部路由", "");
  await expect(panel).toContainText("轨迹列表");
  await choose("全部题型", "");
  await expect(button(/FIXTURE_SAMPLE_/)).toHaveCount(5);
  await choose("全部结果", "Fail");
  await expect(button(/FIXTURE_SAMPLE_/)).toHaveCount(3);
  await click(button(/FIXTURE_SAMPLE_2/), "Trace 2");
  await click(
    button("选择代码符号 double"),
    "选择代码符号 double on failed citation",
  );
  await expect(panel.locator("[data-highlighted=true]")).toContainText(
    "triple",
  );
  await expect(
    panel.locator("[data-highlighted=true] [aria-label=失败]"),
  ).toHaveCount(1);
  await choose("全部结果", "");
  await click(button(/FIXTURE_SAMPLE_5/), "Trace 5");
  await click(
    button("选择代码符号 double"),
    "选择代码符号 double on verified citation",
  );
  await expect(panel.locator("[data-highlighted=true]")).toContainText(
    "def double",
  );
  await expect(
    panel.locator("[data-highlighted=true] [aria-label=通过]"),
  ).toHaveCount(3);
  await button("选择代码符号 double").blur();
  await expect(button("选择代码符号 double")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await capture("03_trace_graph_detail");
  await tab("自进化与失例复盘");
  await click(button("第 3 轮"), "第 3 轮");
  await expect(panel).toContainText("max_reads");
  await click(button(/过拟合拦截/), "过拟合拦截");
  await expect(panel).toContainText("+ min_confidence: 0.9");
  await capture("04_evolution_diff");
  await click(button(/查看轨迹/).nth(1), "Pinned failure → 查看轨迹 2");
  await expect(button(/FIXTURE_SAMPLE_2/)).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await tab("批处理监控");
  await choose("全部状态", "QUARANTINED");
  await expect(page.getByRole("row")).toHaveCount(2);
  await expect(page.getByRole("table")).toContainText("FIXTURE_OAK");
  await choose("全部状态", "");
  const search = page.getByRole("searchbox", { name: "搜索仓库" });
  await search.fill("maple");
  await expect(page.getByRole("row")).toHaveCount(2);
  await expect(page.getByRole("table")).toContainText("FIXTURE_MAPLE");
  clicks.push("Search maple");
  await search.clear();
  await search.blur();
  await expect(page.getByRole("row")).toHaveCount(4);
  await capture("05_batch_monitor");
  await click(button("全部仓库"), "Open repository switcher");
  await click(button(/FIXTURE_CEDAR 盲测集/), "Repository → CEDAR");
  await expect(page.getByRole("row")).toHaveCount(2);
  await tab("轨迹与引用检验");
  await expect(panel).toContainText("盲测集仅显示汇总指标");
  await tab("总览与帕累托");
  await expect(panel).toContainText("FIXTURE_CEDAR · 盲测集");
  await click(button("FIXTURE_CEDAR"), "Reopen repository switcher");
  await capture("06_repo_workspace_switcher");
  await click(button(/FIXTURE_MAPLE 开发集/), "Repository → MAPLE");
  await expect(panel).toContainText("FIXTURE_MAPLE · 开发集");
  await click(button("FIXTURE_MAPLE"), "Switch repository");
  await click(
    button(/FIXTURE_OAK 开发集/),
    "Quarantined repository → empty selection",
  );
  await expect(panel).toContainText("当前仓库和数据集没有匹配结果");
  await expect(panel).not.toContainText("PENDING_RUN");
  await click(button("真实数据"), "Return to real data");
  await expect(page).toHaveURL(/mode=real/);
  urls.push(page.url());
  await expectReal("总览与帕累托");
  await expect(mark).toHaveCount(0);
  await expect(panel).not.toContainText("FIXTURE_");
  // DeepTutor keeps workspace streams open. Wait for the reports themselves.
  for (const view of [
    "轨迹与引用检验",
    "自进化与失例复盘",
    "批处理监控",
    "总览与帕累托",
  ]) {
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
  expect(failures).toEqual([]);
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
        failed_requests: failures.length,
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
  await expect(page.getByLabel("正在加载报告")).toBeVisible();
  await expect(page.getByText(banner)).toBeVisible();
  release();
  await expect(page.getByText("报告加载失败")).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
  await page.getByRole("button", { name: "重试", exact: true }).click();
  await expect(page.getByRole("table")).toContainText("自进化");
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
    const dir = "artifacts/stage3p5_ui";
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
      await expect(button("真实数据")).toHaveAttribute("aria-pressed", "true");
      await expect(button("真实数据")).toBeInViewport();
      await expect(page.locator('a[href*="modelgo.ai"]')).toHaveCount(0);
      await expect(page.getByRole("region", { name: /ModelGo/i })).toHaveCount(
        0,
      );
      await expect(
        page.getByText("模型：DeepSeek API (deepseek-flash)"),
      ).toBeVisible();
      await expect(page.getByText("索引：本地 MiniLM-384")).toBeVisible();
      await expect(page.getByLabel("正在加载报告")).toHaveCount(0);
      await expect(page.locator("body")).not.toContainText(
        /FIXTURE_|PENDING_RUN|非真实评测数据/,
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
    // Use the workspace's existing simplified Chinese preference in this fresh context.
    await page.addInitScript(() => {
      localStorage.setItem("deeptutor-language", "zh");
      localStorage.setItem("deeptutor-response-language", "zh");
    });
    const initial = await page.goto("/eval-lab");
    const url = initial!.url();
    expect(new URL(url).search).toBe("");
    await expect(page).toHaveTitle("评测与轨迹实验室");
    await expect(page.locator("body")).not.toContainText("Eval & Trace Lab");
    expect(new URL(page.url()).searchParams.has("mode")).toBe(false);
    await expect(panel.getByRole("table")).toContainText("自进化");
    const promo = page.getByRole("region", { name: /ModelGo/ });
    await expect(promo).toHaveCount(0);
    for (const split of ["dev", "holdout"]) {
      if (split === "holdout") await button("盲测集").click();
      const g = summary.groups.find(
        (g) => g.split === split && g.category === "ALL",
      )!;
      await expect(panel).toContainText(
        g.repo_id + " · " + (split === "dev" ? "开发集" : "盲测集"),
      );
      for (const id of ["B0", "B1", "B2", "B3"] as const) {
        const row = panel
          .locator("tbody tr")
          .filter({ has: page.locator("td:first-child b", { hasText: id }) });
        const score = row.locator("td").nth(1);
        await expect(score).toHaveText(
          g[id].mean.toFixed(4) + " ± " + g[id].std.toFixed(4),
        );
        await expect(row.locator("td").nth(5)).toHaveText(
          (g[id].pareto.p95_latency_ms / 1000).toFixed(2) + " s",
        );
        await expect(row.locator("td").nth(4)).toHaveText(/^\$\d+\.\d{2,5}$/);
        if (id !== "B0") {
          const p = g[id].paired;
          await expect(row.locator("td").nth(3).locator("b")).toHaveText(
            [p.win, p.tie, p.loss].map(String),
          );
        }
      }
      if (split === "dev") await capture("01_overview");
    }
    await button("开发集").click();
    await expect(panel).toContainText("开发集 · 全部");
    await tab("轨迹与引用检验");
    const detail = page.getByRole("region", { name: "轨迹详情" });
    await expect(detail).toContainText(traces[0].trace_id);
    await expect(panel.locator("button[aria-pressed] code")).toHaveCount(
      traces.length,
    );
    const traceCard = (t: TraceRecord) =>
      page.locator('button[data-trace="' + t.trace_id + '"]');
    await expect(traceCard(traces[0])).toContainText(
      traces[0].sample_id + " · " + traces[0].baseline + " · 第 1 遍",
    );
    await expect(traceCard(traces[0])).not.toContainText(traces[0].trace_id);
    // A policy change may give the first candidate actual cross-file edges.
    // Check the selected graph against its trace, then exercise both headings.
    const checkGraph = async (t: TraceRecord) => {
      const { nodes, edges } = t.graph;
      await expect(detail).toContainText(t.trace_id);
      await expect(panel.getByRole("heading", {
        name: edges.length ? "代码调用与依赖子图" : "召回锚点（单跳直达 · 无调用边）",
        exact: true,
      })).toBeVisible();
      await expect(panel).toContainText(
        nodes.length + " 个节点 · " + edges.length + " 条边",
      );
    };
    await checkGraph(traces[0]);
    await capture("02_trace_inspector");
    const noEdges = traces
      .filter((t) => !t.graph.edges.length)
      .sort((a, b) => b.graph.nodes.length - a.graph.nodes.length)[0];
    expect(noEdges).toBeDefined();
    await traceCard(noEdges).click();
    await checkGraph(noEdges);
    await expect(panel).toContainText("本次轨迹未记录调用边");
    const nodes = panel.locator(
      'svg[aria-label="代码与文档子图"] g[role=button]',
    );
    for (const [ext, kind, icon] of [
      [/\.(md|txt)$/, "文档段落", "lucide-file-text"],
      [/\.(json|yaml|yml|toml)$/, "配置项", "lucide-settings-2"],
      [/\.(py|tsx?|jsx?|go|rs)$/, "代码符号", "lucide-file-code-corner"],
    ] as const) {
      const row = traces.find((t) =>
        t.graph.nodes.some((n) => ext.test(n.file_path)),
      )!;
      await traceCard(row).click();
      await checkGraph(row);
      await expect(panel).toContainText(kind);
      const node = nodes.nth(
        row.graph.nodes.findIndex((n) => ext.test(n.file_path)),
      );
      await expect(node).toHaveAttribute("data-type", kind);
      await expect(node.locator("svg")).toHaveClass(new RegExp(icon));
    }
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
      .filter(
        (t) =>
          t.trace_id.includes("-final-B2-") &&
          t.graph.edges.length > 0 &&
          match(t) >= 0,
      )
      .sort((a, b) => a.answer.length - b.answer.length)[0];
    expect(t).toBeDefined();
    await traceCard(t).click();
    await checkGraph(t);
    await expect(panel).toContainText("置信度");
    await expect(detail).toContainText(t.trace_id);
    await page
      .locator('svg[aria-label="代码与文档子图"] g[role=button]')
      .nth(match(t))
      .click();
    const citation = detail
      .locator("[data-highlighted=true]")
      .filter({ hasText: t.graph.nodes[match(t)].symbol })
      .first();
    await citation.scrollIntoViewIfNeeded();
    await expect(citation).toBeInViewport();
    await expect(citation.locator("[aria-label=通过]")).toHaveCount(3);
    await expect(
      page.getByRole("heading", { name: "代码调用与依赖子图" }),
    ).toBeInViewport();
    await expect(
      citation.locator("[aria-label=通过]").first(),
    ).toBeInViewport();
    await capture("03_trace_expanded");
    await tab("自进化与失例复盘");
    await expect(panel).toContainText(evolution.run_id);
    for (const p of evolution.proposals)
      await expect(button(new RegExp(p.proposal_id))).toContainText(
        {
          REJECTED_GUARDRAIL: "未通过门控",
          REJECTED_OVERFIT: "过拟合拦截",
          PROMOTED: "已晋升",
        }[p.status],
      );
    await capture("04_evolution");
    await tab("批处理监控");
    for (const repo of batch.repos) {
      const row = page.getByRole("row").filter({ hasText: repo.repo_id });
      await expect(row).toContainText(repo.commit_sha.slice(0, 8));
      await expect(row).toContainText("已完成");
    }
    await expect(
      page.getByRole("progressbar", { name: "已用预算" }),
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
          mode: "real",
          backend: await page.getByLabel("评测配置").innerText(),
          views: [
            "总览与帕累托",
            "轨迹与引用检验",
            "自进化与失例复盘",
            "批处理监控",
          ],
          modelgo_cards: await page.locator('a[href*="modelgo.ai"]').count(),
          graph_types_checked: ["文档段落", "配置项", "代码符号"],
          requests,
          screenshots,
          browser: browser.version(),
          first_trace_id: traces[0].trace_id,
          no_edge_trace_id: noEdges.trace_id,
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
