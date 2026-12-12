# Nghiệm thu issue #27 — hướng dẫn trước khi tải ảnh

Ngày 12/12/2026, kiểm tra bằng Chrome trên macOS qua Playwright.
Dùng container tạm và bộ trích xuất giả; không gọi DeepSeek.

- Cấu hình giới hạn 7 MB thay cho mặc định 20 MB. Trang tải ảnh hiển thị
  “Chấp nhận ảnh JPEG, PNG, HEIC và HEIF. Tối đa 7 MB mỗi ảnh.” ngay cạnh
  ô chọn ảnh. Ô chọn ảnh tham chiếu hướng dẫn bằng `aria-describedby`.
- Lựa chọn gửi ảnh cho DeepSeek vẫn được chọn mặc định. Lựa chọn tắt AI
  có hướng dẫn mở bản nháp để nhập thông tin hóa đơn thủ công.
  Hành vi tải ảnh và giá trị lựa chọn giữ nguyên.
- Ở viewport 390 × 844 CSS px, hướng dẫn có cỡ chữ 16 px, chiều cao dòng
  24 px. Văn bản xuống dòng dễ đọc; trang rộng 390 px, không tràn ngang.
- Chọn tệp giả không phải ảnh rồi tải lên: trang trả HTML 400, vẫn hiển thị
  đầy đủ định dạng, giới hạn 7 MB và hướng dẫn DeepSeek/nhập thủ công.
  Trang lỗi cũng rộng 390 px, không tràn ngang.
- Test HTTP xác nhận nội dung với giới hạn 7 MB trên trang ban đầu, lỗi
  thiếu ảnh và lỗi ảnh không hợp lệ. Các test hiện có xác nhận mặc định
  gửi AI và lựa chọn tạo bản nháp không dùng AI.
- `docker compose --profile test run --build --rm test`: 102 test đạt.
  `git diff --check` đạt.

Ảnh kiểm tra cục bộ: `output/playwright/issue27-phone.png`,
`output/playwright/issue27-phone-error.png`; không đưa vào mã nguồn.
Chỉ mô phỏng điện thoại trong Chrome; chưa kiểm tra iOS/Android thật.
