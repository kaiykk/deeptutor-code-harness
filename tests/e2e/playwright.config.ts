import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: __dirname,
  outputDir: "../../.cache/s1/playwright",
  timeout: 100_000,
  expect: { timeout: 12_000 },
  use: {
    baseURL: process.env.LAB_URL || "http://127.0.0.1:18702",
    viewport: { width: 1440, height: 900 },
    locale: "en-US",
    reducedMotion: "reduce",
  },
  projects: [
    {
      name: "chromium",
      use: {
        browserName: "chromium",
        channel: process.env.LAB_BROWSER || "chrome",
      },
    },
  ],
});
