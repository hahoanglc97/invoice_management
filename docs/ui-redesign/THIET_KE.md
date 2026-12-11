# Thiết kế Sổ hóa đơn

## Chỉ dẫn bổ sung từ design-taste-frontend

- Đăng nhập: căn form 384px vào trục giữa, ô nhập và nút cùng mép; chỉ nút Đăng nhập dùng nền xanh đậm.
- Sổ và tải ảnh: thay hai liên kết cùng cấp bằng nút Tải ảnh chính và mục Dòng hàng trong thanh điều hướng. Dùng hàng danh sách có đường phân cách; trạng thái phụ đặt dưới tên trên điện thoại.
- Đối chiếu: ảnh hóa đơn là điểm nhìn chính trên nền xám trung tính, dãy điều khiển zoom sát mép ảnh. Tổng dòng và tổng in đặt cùng trục số bên phải. Nhấn Ghi nhận bằng nút đặc; Lưu nháp dùng nút viền.
- Báo cáo: đặt tổng thành tiền ngay trên bảng, dùng số tabular; canh phải cả tiêu đề và dữ liệu cột tiền. Lọc và xuất Excel nằm theo thứ tự đọc trước bảng.
- Nghiệm thu taste: kiểm tra hai mép nội dung thẳng hàng, chỉ một nút chính mỗi vùng, ảnh giữ đúng tỉ lệ, focus rõ và chuyển trạng thái 120–160ms. Tắt chuyển động khi prefers-reduced-motion. So sánh ở 1440, 1024, 768 và 390px.

Ảnh đối chiếu nằm cùng thư mục. `home`, `upload`, `lines` là giao diện cục bộ sau đăng nhập. `home-demo`, `draft`, `committed`, `lines-demo` dùng hóa đơn mẫu trong container riêng. Hậu tố 1440 hoặc 390 là chiều rộng viewport theo pixel.

Dùng main 0a72c42 làm mốc. Phong cách sổ nhập hàng hiện đại: nền #F3F6F7, giấy #FFFFFF, chữ #192C33, chữ phụ #49616A, hành động chính #105B52, lỗi #9C302B. Font system-ui hỗ trợ tiếng Việt; thân 16/24, tiêu đề 32/40, nhãn 14/20. Nhịp khoảng cách 4/8/12/16/24/32px, input/nút tối thiểu 44px, radius 8px, focus ring 3px. Desktop max-width 1280px; mobile lề 16px. Một hành động chính trên mỗi vùng. Dùng Jinja/CSS/JS hiện có, tài nguyên local. Giữ route, trường form và nghiệp vụ theo docs/SPEC_REWRITE_MINIMAL.md.

```text
Desktop · Đối chiếu hóa đơn
┌ Sổ hóa đơn     Dòng hàng                         Đăng xuất ┐
│ Ảnh gốc · Thu phóng     │ Nhà cung cấp       Ngày hóa đơn │
│                         │ Dòng hàng              Số tiền │
│       Ảnh hóa đơn       │ …                              │
│                         │ Tổng dòng hàng          Tổng in │
│                         │          Lưu nháp    [Ghi nhận] │
└─────────────────────────┴────────────────────────────────┘
Điện thoại · Ảnh ▾ → Thông tin → Thẻ dòng hàng → Tổng → Ghi nhận
```

## [Khung giao diện và đăng nhập](https://github.com/hahoanglc97/invoice_management/issues/10)

Tệp liên quan: app/static/app.css, app/templates/login.html.

Ảnh gốc 1280×720 cho thấy ô mật khẩu rộng khoảng 198px và nút rời bên dưới. Đặt form rộng tối đa 384px, căn giữa ngang, cách đỉnh 16vh. Xếp Sổ hóa đơn → Đăng nhập → nhãn Mật khẩu → input → lỗi nếu có → nút Đăng nhập. Input và nút rộng bằng nhau. Giữ POST, tên field, thông báo sai và khóa tạm thời.

Nghiệm thu: Thử mật khẩu sai, tab từ input tới nút, Enter để gửi. Kiểm tra ở 390px và 1440px.

## [Sổ hóa đơn và tải ảnh](https://github.com/hahoanglc97/invoice_management/issues/11)

Tệp liên quan: app/templates/home.html, app/templates/upload.html, app/static/app.css.

Dùng thanh điều hướng Sổ hóa đơn / Dòng hàng với mục hiện tại được gạch chân và aria-current. Trang chủ xếp tiêu đề và nút Tải ảnh hóa đơn trên cùng hàng; dưới đó hai nhóm Nháp và Đã ghi nhận. Mỗi hàng ưu tiên tên/số hóa đơn, sau đó trạng thái bằng chữ, ngày và số tiền nếu có trong context. Trang tải ảnh dùng một cột tối đa 560px: chọn ảnh → tùy chọn gửi DeepSeek → nút tải. Giữ input file gốc và trạng thái lỗi.

Nghiệm thu: Kiểm tra danh sách rỗng, nháp đang xử lý, lỗi, đã ghi nhận; tên dài xuống dòng; tải ảnh khi tắt AI.

## [Đối chiếu ảnh và ghi nhận hóa đơn](https://github.com/hahoanglc97/invoice_management/issues/12)

Tệp liên quan: app/templates/review.html, app/static/app.css, app/static/review.js nếu cần.

Desktop chia 42% ảnh / 58% form, khoảng cách 24px; giữ ảnh sticky và zoom/pan. Form xếp thông tin hóa đơn → dòng hàng → đối chiếu tổng → Lưu nháp / Ghi nhận. Dùng số tabular và căn phải tiền. Hiển thị nhãn AI cạnh giá trị gợi ý, lỗi dưới đúng trường và cảnh báo tổng cạnh tổng tiền. Đặt Xóa tách khỏi Ghi nhận. Dưới 900px chuyển ảnh thành details trước form; mỗi dòng hàng thành nhóm có nhãn. Giữ tên input, hidden id, hook JS, xác nhận trích xuất lại, chế độ chỉ đọc và mở lại.

Nghiệm thu: Thử quick create, thêm/xóa dòng, lỗi commit, polling, zoom và mở lại; nút lưu/ghi nhận không che ô cuối trên điện thoại.

## [Báo cáo dòng hàng và xuất Excel](https://github.com/hahoanglc97/invoice_management/issues/13)

Tệp liên quan: app/templates/lines.html, app/static/app.css.

Hàng đầu đặt tiêu đề trái, Xuất Excel phải. Dưới là bộ lọc thời gian, nhà cung cấp, sản phẩm, tìm kiếm rồi tổng tiền và bảng. Căn phải cột tiền và số lượng; sticky header. Trên điện thoại đặt lọc thành hai cột hoặc một cột khi thiếu chỗ, chỉ vùng bảng cuộn ngang. Giữ cột ngày và sản phẩm cố định, có nền đặc. Giữ query string, sort và liên kết về hóa đơn.

Nghiệm thu: Lọc theo tháng/sản phẩm, so tổng với XLSX, thử kết quả rỗng, mở hóa đơn từ dòng và cuộn ngang ở 390px.

## [Nghiệm thu giao diện trên ba kích thước](https://github.com/hahoanglc97/invoice_management/issues/14)

Tệp liên quan: Toàn bộ 5 template và app/static.

Dùng dữ liệu hóa đơn giả. Chụp login, danh sách, upload, draft, committed và report ở 1440×960, 768×1024, 390×844. Kiểm tra bàn phím, focus, thứ tự tab, dialog zoom và quay lại form; kiểm tra tiếng Việt có dấu, tên dài, tổng lớn, báo lỗi cạnh trường. So CSS overflow toàn trang với vùng cuộn riêng của bảng.

Nghiệm thu: Đính kèm ảnh trước/sau với dữ liệu giả, ghi viewport và kết quả từng luồng. Chạy docker compose run --rm --build test và báo số test thực tế.
