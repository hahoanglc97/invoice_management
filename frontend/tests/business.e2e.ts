import { expect, test } from "@playwright/test";

test("edits a draft in the explorer and shows its private original", async ({ page }) => {
  const username = process.env.TEST_OWNER_USERNAME;
  const password = process.env.TEST_OWNER_PASSWORD;
  test.skip(!username || !password, "Configure a disposable stack and test owner credentials");
  const label = "NHAP-" + Date.now();

  await page.goto("/");
  await page.getByLabel("Tên đăng nhập").fill(username!);
  await page.getByLabel("Mật khẩu").fill(password!);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page.getByText(`Xin chào, ${username}`)).toBeVisible();
  await page.getByRole("link", { name: "Sản phẩm", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Sản phẩm", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Thêm sản phẩm" }).click();
  await page.getByRole("textbox", { name: "Tên sản phẩm", exact: true }).fill(label);
  await page.getByLabel("Đơn vị cơ sở").fill("gói");
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Sửa sản phẩm" })).toBeVisible();

  await page.getByRole("link", { name: "Hóa đơn", exact: true }).click();
  await page.getByRole("button", { name: "Thêm hóa đơn nháp" }).click();
  const draft = page.locator("form").filter({ has: page.getByRole("heading", { name: "Tạo hóa đơn nháp" }) });
  await draft.getByLabel("Số hóa đơn", { exact: true }).fill(label);
  await draft.getByRole("button", { name: "Lưu", exact: true }).click();
  await page.getByRole("link", { name: "Mở hóa đơn vừa tạo" }).click();
  await expect(page.getByRole("heading", { name: "Hóa đơn " + label })).toBeVisible();

  await page.getByRole("button", { name: "Thêm dòng hàng" }).click();
  const line = page.locator("form").filter({ has: page.getByRole("heading", { name: "Thêm dòng hàng" }) });
  await line.getByLabel("Số dòng").fill("1");
  await line.getByLabel("Tên trên hóa đơn").fill("Dòng hàng thử");
  await line.getByLabel("Tìm sản phẩm").fill(label);
  await line.getByRole("combobox", { name: "Sản phẩm", exact: true }).selectOption({ label });
  await line.getByRole("button", { name: "Thêm số lượng" }).click();
  await line.getByLabel("Số lượng 1", { exact: true }).fill("2");
  await line.getByRole("combobox", { name: "Quy cách đã xác nhận 1", exact: true }).selectOption({ label: "gói × 1" });
  await line.getByLabel("Tiền hàng đã xác nhận (VND)").fill("5000");
  await line.getByLabel("Chiết khấu dòng đã xác nhận (VND)").fill("0");
  await line.getByRole("button", { name: "Lưu", exact: true }).click();
  const cell = page.getByRole("gridcell", { name: "Dòng hàng thử", exact: true });
  await expect(cell).toBeVisible();
  await cell.dblclick();
  const inline = page.locator(".ag-cell-inline-editing input");
  await inline.fill("Dòng đã sửa");
  await inline.press("Enter");
  await expect(page.getByRole("gridcell", { name: "Dòng đã sửa", exact: true })).toBeVisible();

  await page.getByLabel("Ảnh JPEG, PNG, WebP hoặc HEIC/HEIF").setInputFiles({
    name: "anonymous-fixture.png", mimeType: "image/png",
    buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8//8/AwMDEwMDAwMDAwAkBgMB/DXemwAAAABJRU5ErkJggg==", "base64"),
  });
  await page.getByRole("button", { name: "Lưu ảnh" }).click();
  const original = page.getByRole("img", { name: "Hóa đơn, trang 1" });
  await expect(original).toBeVisible();
  await expect.poll(async () => original.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBe(2);
});
