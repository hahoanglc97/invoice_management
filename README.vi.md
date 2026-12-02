# Quản lý hóa đơn

[English](README.md) · **Tiếng Việt**

Ứng dụng hỗ trợ đăng nhập cho chủ cửa hàng, danh mục sản phẩm và nhà cung cấp, hóa đơn nháp, dòng hàng và ảnh hóa đơn. Hướng dẫn này dùng cho máy Linux đã cài Docker Engine và Docker Compose.

## Khởi động lần đầu

1. Sao chép `.env.example` thành `.env`, đặt quyền đọc cho chủ tệp bằng `chmod 600 .env`. Điền hai mật khẩu **khác nhau** được tạo bằng `openssl rand -hex 32`. Giữ `PUBLIC_ORIGIN` đúng với địa chỉ người dùng mở trên trình duyệt.
2. Chạy các lệnh sau trong thư mục dự án. Hai lệnh bảo trì nhận biến mật khẩu từ tệp `.env` đã được nạp vào shell. Nhập và xác nhận mật khẩu chủ cửa hàng khi được hỏi.

   ```sh
   make build
   set -a
   . ./.env
   set +a
   make migrate
   make owner USER_NAME=chu-cua-hang
   unset POSTGRES_PASSWORD APP_DB_PASSWORD
   make start
   make health
   ```

3. Mở [Quản lý hóa đơn](http://127.0.0.1:8080/), đăng nhập và chọn **Trạng thái** để kiểm tra dịch vụ. Dùng `make logs` để xem nhật ký và `make stop` để dừng dịch vụ. Dữ liệu nằm trên các volume riêng và được giữ khi dừng.

Cấu hình mặc định chỉ lắng nghe trên loopback. Trên máy chủ từ xa có thể dùng đường hầm SSH. Khi triển khai cho trình duyệt qua mạng, cấu hình cổng HTTPS bên ngoài trỏ đến Nginx nội bộ và đặt `PUBLIC_ORIGIN` thành địa chỉ HTTPS chính xác. Trình duyệt sẽ nhận cookie Secure. Không mở cổng PostgreSQL hoặc API trực tiếp. Không đưa .env hay dữ liệu thật vào Git.

Để dùng ảnh dựng sẵn, đặt `BACKEND_IMAGE` và `WEB_IMAGE` thành các ảnh trong registry của bạn, chạy `docker compose pull` và bỏ bước `make build`.

## Nhập dữ liệu mua hàng

1. Mở **Sản phẩm** và nhập tên, biến thể, dung lượng và đơn vị cơ sở phù hợp. Nếu số lượng trong một quy cách thay đổi, thêm quy cách thay thế để giữ hệ số trên các dòng đã nhập.
2. Mở **Nhà cung cấp** để quản lý thông tin và xác nhận tên hoặc mã hàng tương ứng với một sản phẩm.
3. Trong **Hóa đơn**, tạo bản nháp. Mở bản nháp để thêm dòng hàng, ghi riêng giá trị in trên hóa đơn và giá trị đã xác nhận, rồi đính kèm ảnh gốc từng trang. Có thể dùng dấu chấm cho phần thập phân, ví dụ `2.5`. Để trống các giá trị chưa xác nhận.
4. **Dòng mua hàng** mặc định hiển thị dữ liệu đã ghi nhận. Chọn **Nháp cần kiểm tra** để xem các dòng đang nhập.

## Đọc hóa đơn từ ảnh

Trong **Hóa đơn**, chọn **Tải ảnh và trích xuất**. Chọn tối đa 10 ảnh JPEG, PNG, WebP hoặc HEIC/HEIF, xác nhận cách nhóm và thứ tự trang, rồi đưa ảnh vào hàng đợi. Mở hóa đơn để xem trạng thái, văn bản OCR hoặc đề xuất trích xuất. Sau khi xử lý, kiểm tra bên ảnh gốc và nhập giá trị đã xác nhận vào bản nháp. Dùng **Xử lý ảnh hóa đơn** để tạo lượt mới và giữ các kết quả trước.

Có thể chọn trực tiếp ảnh HEIC từ iPhone. Mỗi ảnh tối đa 12 MiB và 20 triệu điểm ảnh. Ảnh HEIC hiện trong trình xem sau khi tải lên và tệp gốc được giữ nguyên.

OCR tiếng Việt và tiếng Anh chạy trên máy chủ. Để chỉ xử lý nội bộ, đặt `OCR_MODE=ocr_only`. Trích xuất chữ qua OpenAI cần cấu hình khóa, tên mô hình, giá đầu vào/đầu ra và ngân sách trong `.env`. Mặc định ứng dụng giữ ảnh trên máy chủ. Gửi ảnh cần chế độ `allow_full_vision` và ô đồng ý ở chính lượt xử lý. Chế độ ảnh đã che dữ liệu hiện giữ ảnh nội bộ. Sau khi đổi cấu hình, tạo lại container worker.

## Đối chiếu và ghi nhận mua hàng

Mở **Cần kiểm tra** để tìm các mục chưa xử lý. Trong hóa đơn, xác nhận nhà cung cấp, ngày, hệ số tiền, dòng hàng và số tiền dựa trên ảnh gốc. Khi hai lượt đọc có kết quả khác nhau, ghi rõ giá trị đã xác nhận và lý do. Có thể chọn **Ghi nhận nếu đây là mục bắt buộc cuối cùng** hoặc bấm **Làm mới mục kiểm tra**, rồi **Ghi nhận hóa đơn** khi đã đủ điều kiện. Hóa đơn nghi trùng hoặc có điều chỉnh chưa có chính sách sẽ ở lại để đối chiếu.

Hóa đơn đã ghi nhận có thể được hủy bằng lý do và xác nhận. Hủy ghi nhận giữ nguyên số tiền và lịch sử của hóa đơn, đồng thời loại hóa đơn khỏi dữ liệu mua hàng chính thức.

## Trò chuyện về hóa đơn

Mở **Trò chuyện**, tạo hoặc chọn một cuộc trò chuyện. Chọn, kéo thả hoặc chụp ảnh, xác nhận cách nhóm các trang rồi gửi. Trạng thái xử lý và ảnh nguồn xuất hiện trong cuộc trò chuyện. Để trả lời, bấm **Xem mục đối chiếu**, chọn mục trên một hóa đơn và nhập câu trả lời, ví dụ “Đơn vị là thùng, giá ghi theo nghìn đồng”. Kiểm tra nội dung đề xuất rồi bấm **Áp dụng câu trả lời**. Chỉ chọn ghi nhận khi muốn đưa hóa đơn đủ điều kiện vào sổ mua hàng.

Để tìm hóa đơn đã ghi nhận từ cuộc trò chuyện khác, nhập “Tìm hóa đơn số” và số hóa đơn. Xem phần [Tra cứu và xuất báo cáo](#tra-cứu-và-xuất-báo-cáo) để phân tích dữ liệu mua hàng.

## Kiểm thử

- Backend cơ bản với Python 3.12. Trong `backend`, tạo môi trường ảo, cài bằng `python -m pip install -r requirements-dev.lock` và chạy `python -m pytest`.
- Kiểm thử PostgreSQL. Dùng cơ sở dữ liệu biệt lập đã được migrate, tạo tài khoản thử có tên `chủ-cửa-hàng` và mật khẩu `fixture-password-only`. Từ `backend`, đặt `DB_HOST`, `DB_PORT`, `APP_DB_PASSWORD`, `POSTGRES_PASSWORD` và chạy `RUN_POSTGRES_TESTS=1 python -m pytest`. Tuyệt đối không dùng cơ sở dữ liệu thật.
- Frontend với Node 22. Trong `frontend`, chạy `npm ci`, `npm run build` và `npm test`.
- Kiểm thử trình duyệt và giới hạn đăng nhập. Trên một stack Compose chạy riêng cho kiểm thử, dùng tài khoản thử vừa tạo. Trong `frontend`, chạy `npx playwright install chromium`, rồi chạy `npm run test:e2e` với `TEST_ORIGIN`, `TEST_OWNER_USERNAME` và `TEST_OWNER_PASSWORD`. Dùng stack thử riêng vì bài kiểm thử tiêu thụ hạn mức đăng nhập.

Xem [kế hoạch](TASKS.md) và [kiến trúc triển khai](docs/DEPLOYMENT.md).

## Tra cứu và xuất báo cáo

Trang chủ hiển thị tổng tiền đã ghi nhận, hóa đơn gần đây, mục cần đối chiếu và tác vụ xử lý lỗi. Chọn khoảng ngày, nhà cung cấp hoặc sản phẩm để lọc số liệu. Khi lọc theo sản phẩm, tổng tiền là tiền các dòng của sản phẩm đó.

Trong **Báo cáo**, chọn hóa đơn hoặc dòng mua hàng rồi tải CSV hoặc XLSX. Mỗi lần xuất tối đa 10.000 dòng. Các ô số tiền và số lượng trong XLSX dùng dạng văn bản để giữ nguyên chữ số. Từ kết quả tra cứu, chọn **Xem dữ liệu nguồn** hoặc mở hóa đơn để xem bản gốc. Giá hiển thị là giá mua lịch sử.

Trong **Trò chuyện**, mục **Tra cứu mua hàng theo bộ lọc** hoạt động khi không có OpenAI. Nếu bật tùy chọn gửi câu hỏi, máy chủ có thể gửi câu hỏi đã lọc để chọn công cụ. Chỉ nhập thông tin cần thiết, tránh địa chỉ, số điện thoại và dữ liệu riêng. Quản trị viên cấu hình `OPENAI_QUERY_MODEL`, khóa API và hạn mức chi phí trong môi trường của worker.

## Vận hành và ngân sách AI

Mở **Cài đặt** để xem dung lượng trống, số tác vụ chờ/lỗi, thời điểm sao lưu và chi phí AI trong tháng theo giờ Việt Nam. Chủ cửa hàng có thể sửa chế độ OCR, quyền gửi ảnh, tên mô hình, giá mỗi triệu token và hạn mức USD. Khóa API nằm trong môi trường riêng của worker. Đặt ngân sách `0` để chặn yêu cầu tính phí mới. Khoản chưa nhận được số token vẫn được giữ trong ngân sách. Lần gọi đã được cấp ngân sách có thể kết thúc sau khi đổi thiết lập.

Khi dịch vụ AI không khả dụng, dùng OCR cục bộ, sửa bản nháp, tra cứu có bộ lọc và xuất báo cáo như bình thường. Với chế độ chỉ đọc ảnh bằng AI, chuyển về **Ưu tiên OCR** hoặc **Chỉ OCR cục bộ** để đọc ảnh trên máy.

## Sao lưu và khôi phục

Chạy lệnh tại thư mục dự án bằng Python 3.10 trở lên. Chọn lúc cửa hàng ít sử dụng và chờ hàng đợi hết tác vụ đang chạy. Sao lưu tạm dừng web, API và worker, giữ PostgreSQL chạy, rồi khởi động lại những dịch vụ trước đó đang chạy. Chỉ chạy một lệnh bảo trì tại một thời điểm, và tránh sửa cơ sở dữ liệu trực tiếp trong lúc sao lưu.

```sh
mkdir -p /duong-dan/bao-mat
python3 scripts/backup.py backup /duong-dan/bao-mat/invoice-backup-2026-11-27 --project TEN_DU_AN
python3 scripts/backup.py verify /duong-dan/bao-mat/invoice-backup-2026-11-27
python3 scripts/backup.py prune /duong-dan/bao-mat --days 30
```

Lệnh `prune` hiển thị bản sao lưu hợp lệ quá hạn. Thêm `--apply` để thực sự xóa sau khi kiểm tra bản lưu bên ngoài. Giữ cả thư mục sao lưu cùng nhau, dùng ổ hoặc kho lưu trữ được mã hóa, và giữ khóa khôi phục riêng. Sau khi chép ra ngoài máy chủ, giải mã vào thư mục bảo mật và chạy lại `verify`. Kiểm tra khả năng đăng nhập, tổng tiền và ảnh nguồn trên môi trường khôi phục thử định kỳ. Tệp sao lưu có dữ liệu riêng và mã băm mật khẩu của chủ cửa hàng.

Để diễn tập khôi phục, dùng một tên dự án Compose và một cổng chưa từng dùng cho hệ thống đang chạy. Thiết lập cấu hình cần thiết theo `configuration.json` và cấp mật khẩu cơ sở dữ liệu mới cho môi trường đích. Dùng ảnh ứng dụng tương thích với phiên bản trong bản sao lưu.

```sh
export WEB_PORT=18099 PUBLIC_ORIGIN=http://127.0.0.1:18099
python3 scripts/backup.py restore /duong-dan/bao-mat/invoice-backup-2026-11-27 --project invoice_restore_test --confirm-project invoice_restore_test
docker compose -p invoice_restore_test up -d --wait
sh scripts/healthcheck.sh "$PUBLIC_ORIGIN"
sh scripts/monitor.sh invoice_restore_test
```

Khôi phục yêu cầu volume mới. Mở URL thử, đăng nhập bằng tài khoản có trong bản sao lưu, xem hóa đơn và ảnh gốc, rồi đối chiếu tổng tiền bằng báo cáo. Sau khi kiểm tra, dừng dự án thử bằng `docker compose -p invoice_restore_test stop`.

Trên máy đích, thử tải bằng một dự án Compose riêng với dữ liệu tổng hợp. Cấp `TEST_OWNER_USERNAME` và `TEST_OWNER_PASSWORD` của tài khoản thử trong môi trường, rồi chạy:

```sh
fixture=$(mktemp)
python3 scripts/check-production.py seed "$PUBLIC_ORIGIN" "$fixture"
sh scripts/monitor.sh TEN_DU_AN_THU
python3 scripts/check-production.py load "$PUBLIC_ORIGIN" "$fixture"
sh scripts/monitor.sh TEN_DU_AN_THU
```

Ghi lại bộ nhớ khả dụng của máy chủ, sự kiện hết bộ nhớ, thời gian OCR và độ trễ p95. Chỉ chạy `seed` và `load` trên dự án thử vì chúng tạo hóa đơn và ảnh tổng hợp.
