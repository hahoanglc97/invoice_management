# Nghiệm thu giao diện

Nhánh `ui-modern`, thực hiện các issue #10–#14 từ main `0a72c42`.

## Ảnh trước và sau

Ảnh trước nằm trực tiếp trong thư mục này. Ảnh sau nằm trong `after/`.
Tên ảnh gồm màn hình và chiều rộng viewport. Dữ liệu hóa đơn mẫu được tạo
trong container tạm, tắt DeepSeek.

Đã chụp login, upload, draft, committed, lines-demo, home-demo ở
1440×960, 1024×768, 768×1024 và 390×844. Các ảnh sau là ảnh viewport.

## Kết quả

- Cả sáu màn hình không tràn ngang toàn trang ở bốn kích thước.
- Đăng nhập sai có thông báo, Tab từ mật khẩu tới nút, Enter gửi form thành công.
- Tạo nhanh nhà cung cấp, thêm/xóa dòng, mở/đóng dialog ảnh hoạt động.
- Số lượng 1,5 và đơn giá 25.000 tự điền thành tiền 37.500.
- Ghi nhận thiếu ngày hiển thị lỗi tại trường, bổ sung ngày rồi lưu nháp thành công.
- HTTP workflow tạo và ghi nhận hóa đơn mẫu thành công, hiển thị trong báo cáo.
- `docker compose run --rm --build test` đạt 66 test. Bộ test kiểm tra lọc,
  tổng, XLSX, commit, reopen, extraction và auth qua HTTP, không gọi DeepSeek.
- Kiểm tra diff không có lỗi khoảng trắng.

## Giới hạn

Nghiệm thu chạy bằng Chrome desktop mô phỏng viewport. Chưa kiểm tra trên
thiết bị iOS/Android thật. Ảnh mẫu có một dòng hàng. Polling và lỗi DeepSeek
được bộ test HTTP bao phủ, lần nghiệm thu giao diện này tắt gọi dịch vụ thật.
