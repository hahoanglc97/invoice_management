import { expect, test } from "@playwright/test";

test("chat uploads a private image, restores its session, and confirms a scoped answer", async ({ page, baseURL }) => {
  const username = process.env.TEST_OWNER_USERNAME;
  const password = process.env.TEST_OWNER_PASSWORD;
  test.skip(!username || !password, "Configure a disposable stack and test owner credentials");
  await page.goto("/");
  await page.getByLabel("Tên đăng nhập").fill(username!);
  await page.getByLabel("Mật khẩu").fill(password!);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await page.getByRole("link", { name: "Trò chuyện", exact: true }).click();
  await page.getByRole("button", { name: "Cuộc trò chuyện mới" }).click();
  const file = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 1000;
    canvas.height = 360;
    const drawing = canvas.getContext("2d")!;
    drawing.fillStyle = "white";
    drawing.fillRect(0, 0, 1000, 360);
    drawing.fillStyle = "black";
    drawing.font = "48px sans-serif";
    drawing.fillText("HÓA ĐƠN THỬ 2468", 35, 80);
    drawing.fillText("TỔNG TIỀN 340000", 35, 165);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  await page.getByLabel("Chọn hoặc kéo ảnh").setInputFiles({ name: "chat.png", mimeType: "image/png", buffer: Buffer.from(file, "base64") });
  await page.getByRole("textbox", { name: "Tin nhắn" }).fill("Hóa đơn trò chuyện thử");
  const stream = page.waitForResponse(response => response.url().includes("/stream?message_id=") &&
    response.headers()["content-type"]?.includes("text/event-stream"));
  await page.getByRole("button", { name: "Gửi tin nhắn" }).click();
  expect((await stream).ok()).toBe(true);
  await expect(page.getByText("Đã xử lý 1/1 hóa đơn.", { exact: false })).toBeVisible({ timeout: 25_000 });
  await page.reload();
  await expect(page.getByText("Hóa đơn trò chuyện thử", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Ảnh nguồn · Trang 1" }).click();
  await expect(page.getByRole("dialog", { name: "Ảnh hóa đơn gốc" })).toBeVisible();
  await page.getByRole("button", { name: "Đóng ảnh" }).click();
  await page.getByRole("button", { name: "Xem mục đối chiếu" }).click();
  await page.getByLabel("Số tiền in dùng đồng hay nghìn đồng? Hãy xác nhận hệ số.").check();
  await page.getByRole("button", { name: "Giá theo nghìn đồng" }).click();
  await page.getByRole("button", { name: "Gửi tin nhắn" }).click();
  await page.getByRole("button", { name: "Áp dụng câu trả lời", exact: true }).click();
  await expect(page.getByText("Đã áp dụng câu trả lời.", { exact: false })).toBeVisible();

  const session = await (await page.request.get("/api/auth/me")).json();
  const headers = { Origin: baseURL!, "X-CSRF-Token": session.csrf_token };
  const number = "CHAT-" + Date.now();
  async function post(path: string, data: object, more = {}, status = 201) {
    const result = await page.request.post("/api" + path, { data, headers: { ...headers, ...more } });
    expect(result.status(), await result.text()).toBe(status);
    return result.json();
  }
  const supplier = await post("/suppliers", { name: number });
  const product = await post("/products", { canonical_name: number, base_unit: "gói" });
  const catalog = await (await page.request.get("/api/products/" + product.id)).json();
  const invoice = await post("/invoices", {
    invoice_number: number, supplier_id: supplier.id, invoice_date: "2026-11-26",
    monetary_scale: "1", subtotal_amount: "7000", adjustment_amount: "0", total_amount: "7000",
  });
  await post("/invoices/" + invoice.id + "/items", {
    line_number: 1, product_id: product.id, raw_quantities: [{ quantity: "2", product_unit_id: catalog.units[0].id }],
    gross_amount: "7000", discount_amount: "0",
  }, { "If-Match": '"1"' });
  await post("/invoices/" + invoice.id + "/commit", {}, { "If-Match": '"2"', "Idempotency-Key": number }, 200);
  const previousChat = page.url();
  await page.getByRole("button", { name: "Cuộc trò chuyện mới" }).click();
  await expect.poll(() => page.url()).not.toBe(previousChat);
  await page.getByRole("textbox", { name: "Tin nhắn" }).fill("Tìm hóa đơn số " + number);
  await page.getByRole("button", { name: "Gửi tin nhắn" }).click();
  await expect(page.getByRole("link", { name: "Hóa đơn " + number })).toBeVisible();
  await expect(page.getByRole("cell", { name: "7000" })).toBeVisible();
  await page.getByText("Tra cứu mua hàng theo bộ lọc").click();
  await page.getByRole("combobox", { name: "Tra cứu", exact: true }).selectOption("get_latest_purchase_prices");
  await page.getByLabel("Tên sản phẩm chính xác").fill(number);
  await page.getByRole("button", { name: "Tra cứu", exact: true }).click();
  await expect(page.getByText("Các lần mua vào ngày mới nhất")).toBeVisible();
  await page.getByRole("link", { name: "Xem dữ liệu nguồn" }).click();
  await expect(page.getByRole("heading", { name: "Báo cáo mua hàng" })).toBeVisible();
  await expect(page.getByRole("cell", { name: number, exact: true }).first()).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Tải XLSX" }).click()]);
  expect(download.suggestedFilename()).toBe("mua-hang.xlsx");
  await page.getByRole("link", { name: "Cài đặt" }).click();
  await expect(page.getByRole("heading", { name: "Ngân sách AI tháng này" })).toBeVisible();
  const budget = page.getByLabel("Ngân sách tháng (USD)");
  await budget.fill("4.25");
  await page.getByRole("button", { name: "Lưu cài đặt" }).click();
  await expect(page.getByText("Đã lưu cài đặt.")).toBeVisible();
  await page.reload();
  await expect(budget).toHaveValue("4.25");


});
