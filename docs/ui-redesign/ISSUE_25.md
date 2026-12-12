# Nghiệm thu issue #25 — bộ lọc báo cáo và tháng lịch

Ngày 12/12/2026, kiểm tra bằng Chrome 158.0.8127.108 trên macOS qua Playwright.
Dùng container tạm và bộ trích xuất giả; không gọi DeepSeek.

- Ở viewport 390 × 844 CSS px, bộ lọc đóng khi mở trang. Khoảng ngày kết thúc
  ở 333 px, tổng ở 387 px, bảng bắt đầu ở 491 px. Chiều rộng trang 390 px.
- Mở bộ lọc, chọn năm 2024, tháng 2, nhà cung cấp, sản phẩm và tìm `MONTH`.
  Đóng rồi mở giữ nguyên các lựa chọn và chuỗi tìm. Áp dụng tháng giữ cả ba
  bộ lọc, hiển thị 01/02/2024–29/02/2024, hai dòng `MONTH-1`, `MONTH-2`, tổng 300 đ.
- Bấm tải Excel từ báo cáo trên. Đọc tệp bằng openpyxl: đúng hai dòng,
  thành tiền 100 đ và 200 đ, tổng 300 đ. Không có dòng ngoài tháng.
- Ở desktop 1440 × 900 CSS px, bộ lọc mở sẵn. Năm, tháng, nhà cung cấp,
  sản phẩm và tìm kiếm giữ nguyên. Chiều rộng trang 1440 px.
- Các liên kết Tháng này, Tháng trước còn đủ bộ lọc đã áp dụng.
- `docker compose --profile test run --build --rm test`: 100 test đạt.
  Có kiểm tra tháng 2 năm nhuận, tháng 2 thường, tháng 12, tháng/năm sai,
  bộ lọc kết hợp và Excel khớp báo cáo. `git diff --check` đạt.

Ảnh kiểm tra cục bộ: `output/playwright/issue25-phone.png`,
`output/playwright/issue25-desktop.png`; không đưa vào mã nguồn.
Chỉ mô phỏng điện thoại trong Chrome; chưa kiểm tra iOS/Android thật.
