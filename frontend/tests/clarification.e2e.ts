import { expect, test } from "@playwright/test";

test("answers the last invoice review and publishes the invoice", async ({ page, baseURL }) => {
  const username = process.env.TEST_OWNER_USERNAME;
  const password = process.env.TEST_OWNER_PASSWORD;
  test.skip(!username || !password, "Configure a disposable stack and test owner credentials");
  const label = "REVIEW-" + Date.now();
  await page.goto("/");
  await page.getByLabel("Tên đăng nhập").fill(username!);
  await page.getByLabel("Mật khẩu").fill(password!);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page.getByText(`Xin chào, ${username}`)).toBeVisible();

  const session = await (await page.request.get("/api/auth/me")).json();
  const headers = { Origin: baseURL!, "X-CSRF-Token": session.csrf_token };
  async function post(path: string, data: object, version?: number) {
    const response = await page.request.post("/api" + path, {
      headers: version ? { ...headers, "If-Match": '"' + version + '"' } : headers, data,
    });
    expect(response.status(), await response.text()).toBe(201);
    return response.json();
  }
  const supplier = await post("/suppliers", { name: label });
  const product = await post("/products", { canonical_name: label, base_unit: "gói" });
  const catalog = await (await page.request.get("/api/products/" + product.id)).json();
  const entry = await post("/invoices", {
    supplier_id: supplier.id, invoice_number: label, monetary_scale: "1",
    subtotal_amount: "340000", adjustment_amount: "0", total_amount: "340000",
  });
  await post("/invoices/" + entry.id + "/items", {
    product_id: product.id, line_number: 1, raw_product_name: "Mì gói",
    raw_quantities: [{ quantity: "2", product_unit_id: catalog.units[0].id }],
    gross_amount: "340000", discount_amount: "0",
  }, entry.version);

  await page.getByRole("link", { name: "Cần kiểm tra" }).click();
  await expect(page.getByRole("heading", { name: "Hóa đơn cần kiểm tra" })).toBeVisible();
  await page.goto("/hoa-don/" + entry.id);
  await page.getByText("Ngày ghi trên hóa đơn là ngày nào?", { exact: true }).click();
  await page.getByLabel("Ngày đã xác nhận").fill("2026-09-22");
  await page.getByLabel("Ghi nhận nếu đây là mục bắt buộc cuối cùng").check();
  await page.getByRole("button", { name: "Xác nhận câu trả lời" }).click();
  await expect(page.getByText("Hóa đơn đã được ghi nhận vào sổ mua hàng.")).toBeVisible();
  const official = await (await page.request.get("/api/invoice-items?invoice_id=" + entry.id)).json();
  expect(official.items).toHaveLength(1);
});
