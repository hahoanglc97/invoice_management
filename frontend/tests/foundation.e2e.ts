import { expect, test } from "@playwright/test";

test("owner can navigate, reload, and sign out, and the login limit applies", async ({ page, request, baseURL }) => {
  const username = process.env.TEST_OWNER_USERNAME;
  const password = process.env.TEST_OWNER_PASSWORD;
  test.skip(!username || !password, "Configure a disposable stack and test owner credentials");

  await page.goto("/");
  await page.getByLabel("Tên đăng nhập").fill(username!);
  await page.getByLabel("Mật khẩu").fill(password!);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page.getByText(`Xin chào, ${username}`)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Tổng quan mua hàng" })).toBeVisible();
  await page.getByRole("link", { name: "Trạng thái" }).click();
  await expect(page.getByText("Cơ sở dữ liệu và bộ nhớ riêng đã sẵn sàng.")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Trạng thái hệ thống" })).toBeVisible();
  await page.getByRole("button", { name: "Đăng xuất" }).click();
  await expect(page.getByRole("heading", { name: "Đăng nhập" })).toBeVisible();

  let sawRateLimit = false;
  for (let attempt = 0; attempt < 7; attempt++) {
    const response = await request.post("/api/auth/login", {
      headers: { Origin: baseURL! },
      data: { username, password: "wrong-fixture-password" },
    });
    if (response.status() === 429) {
      expect(await response.json()).toMatchObject({ error: { code: "rate_limited" } });
      expect(response.headers()["retry-after"]).toBeTruthy();
      sawRateLimit = true;
      break;
    }
    expect(response.status()).toBe(401);
  }
  expect(sawRateLimit).toBe(true);
  const privatePath = await request.get("/data/originals/example.jpg");
  expect(privatePath.status()).toBe(404);
});
