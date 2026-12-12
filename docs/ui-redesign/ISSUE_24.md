# Nghiệm thu issue #24 — ảnh hóa đơn trên điện thoại

Ngày 12/12/2026, kiểm tra bằng Chrome 158.0.8127.108 trên macOS qua Playwright.
Viewport 390 × 844 CSS px mô phỏng điện thoại; chưa kiểm tra iOS/Android thật.
Viewport desktop: 1440 × 900 CSS px.

- Dùng hóa đơn nháp ba dòng hàng trong container tạm và bộ trích xuất giả,
  không gọi DeepSeek. Ảnh mẫu dùng để kiểm tra hiển thị và thao tác.
- Ở 390 × 844, ảnh xem trước cao 96 px. Trường nhà cung cấp nằm trọn trong
  màn hình đầu: cạnh dưới ở 641 px khi tắt AI, 787 px khi đã trích xuất và
  hiện cả xác nhận ghi đè cùng nút trích xuất lại. Không tràn ngang toàn trang.
- Mở ảnh toàn màn hình, phóng to, đặt lại và đóng thành công. Điều khiển ảnh
  nằm trong viewport. Số hóa đơn, ghi chú và tên in của dòng thứ hai chưa lưu
  giữ nguyên khi quay lại nháp.
- Ở 1440 × 900, ảnh và biểu mẫu vẫn thành hai cột, cách nhau 24 px;
  ba dòng hàng còn nguyên, không tràn ngang. Mở ảnh, phóng to và nhấn Escape
  giữ nguyên số hóa đơn chưa lưu.
- `docker compose --profile test run --build --rm test`: 93 test đạt,
  dùng dữ liệu tạm và bộ trích xuất giả. `git diff --check` đạt.

Ảnh chụp kiểm tra cục bộ nằm trong `output/playwright/issue24-phone.png` và
`output/playwright/issue24-phone-extracted.png`, không đưa vào mã nguồn.
