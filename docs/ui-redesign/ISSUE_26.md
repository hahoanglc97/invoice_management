# Nghiệm thu issue #26 — sửa khoảng ngày trong báo cáo

Ngày 12/12/2026, kiểm tra bằng Chrome trên macOS qua Playwright.
Dùng container tạm và bộ trích xuất giả; không gọi DeepSeek.

- Ở viewport 390 × 844 CSS px, bộ lọc đóng khi mở báo cáo hợp lệ.
  Mở bộ lọc, chọn nhà cung cấp, sản phẩm, tìm `MONTH`, nhập từ 29/02/2024
  đến 01/02/2024 rồi bấm Lọc. Trang trả HTML 422; bộ lọc mở sẵn.
- Thông báo “Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.” nằm ngay
  dưới Đến ngày. Hai ô ngày có `aria-invalid` và cùng tham chiếu thông báo.
  Trang rộng 390 px, không tràn ngang. Hai ngày và ba bộ lọc giữ nguyên.
  Không hiển thị tổng, bảng kết quả hay nút tải Excel khi khoảng ngày sai.
- Sửa Đến ngày thành 29/02/2024 rồi bấm Lọc: khoảng ngày bằng nhau hợp lệ,
  chỉ có các dòng `MONTH-2`, tổng 400 đ trong dữ liệu kiểm tra hiện có.
  Đổi Từ ngày thành 01/02/2024 rồi bấm Lọc: có hai dòng `MONTH-1` và hai dòng
  `MONTH-2`, tổng 600 đ. Nhà cung cấp, sản phẩm và tìm kiếm vẫn giữ nguyên.
- Kiểm tra HTTP đọc lại giá trị trong biểu mẫu HTML rồi gửi lại: khoảng
  ngày sai, sửa ngày, ngày bằng nhau, áp dụng tháng từ khoảng sai, và Excel.
  Dữ liệu riêng cho test xác nhận đủ bộ lọc nhà cung cấp, sản phẩm, tìm kiếm
  và ngày. Excel vẫn trả JSON 422 khi ngày bắt đầu sau ngày kết thúc.
- `docker compose --profile test run --build --rm test`: 101 test đạt.
  `git diff --check` đạt.

Ảnh kiểm tra cục bộ: `output/playwright/issue26-phone-error.png`,
`output/playwright/issue26-phone-corrected.png`; không đưa vào mã nguồn.
Chỉ mô phỏng điện thoại trong Chrome; chưa kiểm tra iOS/Android thật.
