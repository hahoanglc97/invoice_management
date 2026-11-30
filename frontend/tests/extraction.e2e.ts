import { expect, test } from "@playwright/test";

test("uploads an invoice and reads the local worker output", async ({ page }) => {
  const username = process.env.TEST_OWNER_USERNAME;
  const password = process.env.TEST_OWNER_PASSWORD;
  test.skip(!username || !password, "Configure a disposable stack and test owner credentials");
  await page.goto("/");
  await page.getByLabel("Tên đăng nhập").fill(username!);
  await page.getByLabel("Mật khẩu").fill(password!);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await page.getByRole("link", { name: "Hóa đơn", exact: true }).click();

  const base64 = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 1200;
    canvas.height = 440;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "white";
    context.fillRect(0, 0, 1200, 440);
    context.fillStyle = "black";
    context.font = "52px sans-serif";
    context.fillText("HÓA ĐƠN 123", 45, 85);
    context.fillText("MÌ GÓI                        4                         340000", 45, 170);
    context.fillText("TỔNG TIỀN                                           340000", 45, 260);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  await page.getByRole("button", { name: "Tải ảnh và trích xuất" }).click();
  await page.getByLabel("Ảnh hóa đơn (tối đa 10 ảnh)").setInputFiles({
    name: "synthetic-invoice.png", mimeType: "image/png", buffer: Buffer.from(base64, "base64"),
  });
  await page.getByRole("button", { name: "Đưa vào hàng đợi" }).click();
  await page.getByRole("link", { name: "Mở hóa đơn 1" }).click();
  const result = page.getByText(/OCR tại máy chủ · Đã xử lý/);
  await expect(result).toBeVisible({ timeout: 25_000 });
  await result.click();
  await page.getByRole("button", { name: "Xem văn bản OCR" }).click();
  await expect(page.locator(".ocr-text")).toContainText("340000");
  await expect(page.getByRole("img", { name: "Hóa đơn, trang 1" })).toBeVisible();
});
