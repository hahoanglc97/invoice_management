import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  testMatch: "*.e2e.ts",
  workers: 1,
  use: { baseURL: process.env.TEST_ORIGIN ?? "http://127.0.0.1:8080" },
});
