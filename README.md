# Sổ hóa đơn

Ứng dụng quản lý hóa đơn mua hàng cho một cửa hàng tại Việt Nam và một chủ cửa hàng. Tải một ảnh hóa đơn, dùng DeepSeek gợi ý thông tin hoặc nhập thủ công, rà soát bản nháp rồi ghi nhận. Chỉ dòng hàng của hóa đơn đã ghi nhận mới xuất hiện trong báo cáo và tệp Excel.

## Yêu cầu

- Docker Desktop trên Mac, hoặc Docker Engine và Docker Compose trên máy chủ.
- Git để tải và cập nhật mã nguồn.
- Khóa API DeepSeek nếu muốn trích xuất bằng AI. Có thể để trống và nhập thủ công.

## Cài đặt lần đầu

Thực hiện các lệnh trong thư mục dự án. Không chia sẻ nội dung `.env`.

1. Tải mã nguồn và vào thư mục dự án. Thay `<repository-address>` bằng địa chỉ kho mã nguồn:

   ```sh
   git clone <repository-address>
   cd invoice_management
   ```

2. Tạo cấu hình riêng từ tệp mẫu:

   ```sh
   cp .env.example .env
   ```

3. Tạo mật khẩu đăng nhập:

   ```sh
   docker compose run --rm --no-deps app python -m app.password_hash
   ```

   Nhập mật khẩu tại `Password:`, rồi nhập lại tại `Confirm password:`. Ký tự không hiện khi gõ. Lệnh in một dòng `APP_PASSWORD_HASH=...`; chép toàn bộ dòng này vào `.env`, thay dòng `APP_PASSWORD_HASH=`. Giữ giá trị này riêng tư.

4. Tạo khóa ký phiên đăng nhập:

   ```sh
   openssl rand -hex 32
   ```

   Chép kết quả vào sau `SECRET_KEY=` trong `.env`. Giữ khóa riêng tư. Đổi khóa này sẽ đăng xuất mọi phiên hiện tại.

5. Nếu dùng AI, điền `DEEPSEEK_API_KEY=` trong `.env`. Nếu nhập thủ công, để trống. Giữ `APP_BIND=127.0.0.1` khi dùng Cloudflare Tunnel trên cùng máy. Đổi `APP_PORT` nếu cổng 8000 đang được dùng.

6. Khởi động ứng dụng:

   ```sh
   docker compose up --build -d
   ```

   Mở <http://127.0.0.1:8000> trên máy chạy ứng dụng, hoặc dùng cổng đã đặt trong `APP_PORT`. Khi truy cập từ xa, dùng địa chỉ Cloudflare Tunnel đã cấu hình. Kiểm tra trạng thái bằng `docker compose ps` hoặc mở `/health` trên cùng địa chỉ.

7. Tại **Đăng nhập**, nhập **Mật khẩu** đã tạo và bấm **Đăng nhập**. Bấm **Đăng xuất** khi cần kết thúc phiên.

## Sử dụng hằng ngày

### Tải ảnh và trích xuất hoặc nhập thủ công

1. Tại **Sổ hóa đơn**, bấm **Tải ảnh hóa đơn**.
2. Dùng **Chọn hoặc chụp một ảnh hóa đơn**. Mỗi lần tải một ảnh JPEG, PNG, HEIC hoặc HEIF. Giới hạn mặc định là 20 MB; trang tải ảnh hiển thị giới hạn theo `MAX_UPLOAD_MB`.
3. Chọn **Gửi ảnh cho DeepSeek để trích xuất** nếu muốn gửi ảnh cho dịch vụ DeepSeek. Đây là lựa chọn mặc định và cần khóa API hợp lệ. Chọn **Không gửi ảnh cho AI** để nhập thủ công, kể cả khi đã cấu hình khóa.
4. Bấm **Tải ảnh lên**. Ứng dụng giữ ảnh gốc và mở **Rà soát hóa đơn** ở trạng thái **Nháp**.
5. Nếu dùng AI, chờ **Đã trích xuất**; trang tự cập nhật khi hoàn tất. Chưa thể sửa nháp khi đang trích xuất. Nếu thấy **Trích xuất thất bại**, đọc lỗi rồi nhập thủ công hoặc bấm **Trích xuất lại**. Khi nháp đã có dữ liệu, chọn **Tôi xác nhận trích xuất lại có thể ghi đè thông tin đã sửa.** rồi xác nhận hộp thoại để tiếp tục.
6. Nếu chọn nhập thủ công, trang báo **Đã tắt trích xuất AI**. Điền các trường và bấm **Thêm dòng** để bắt đầu.

### Rà soát, lưu nháp và ghi nhận

1. Đối chiếu thông tin với **Ảnh hóa đơn**. Dùng **Thu phóng**, **Toàn màn hình** hoặc **Tải ảnh gốc** khi cần đọc rõ.
2. Kiểm tra **Nhà cung cấp**, **Số hóa đơn**, **Ngày hóa đơn**, **Tổng in trên hóa đơn (đ)** và **Ghi chú**. Chọn nhà cung cấp từ gợi ý; nếu chưa có, dùng **Tạo nhà cung cấp mới**.
3. Kiểm tra từng **Dòng hàng**: **Tên in trên hóa đơn**, **Đơn vị in**, **Sản phẩm**, **Số lượng**, **Đơn giá (đ)** và **Thành tiền (đ)**. Chọn sản phẩm từ gợi ý hoặc dùng **Tạo sản phẩm mới**. Mỗi sản phẩm gắn với một đơn vị; chọn đúng đơn vị, không tự quy đổi. Dùng **Thêm dòng** hoặc **Xóa dòng** để sửa số dòng.
4. Nhập tiền bằng số nguyên đồng, ví dụ `125000`; số lượng có thể là số thập phân, ví dụ `1,5`. Đối chiếu **Tổng dòng hàng** với tổng in và xử lý cảnh báo sai tổng hoặc hóa đơn trùng trước khi ghi nhận. Thông tin AI chỉ là gợi ý, chủ cửa hàng cần kiểm tra lại.
5. Bấm **Lưu nháp** để lưu phần đang nhập và làm tiếp sau. Thay đổi chưa bấm lưu sẽ chưa được lưu. Nháp nằm trong mục **Nháp** của **Sổ hóa đơn**, chưa tính vào báo cáo.
6. Khi đã kiểm tra đủ, bấm **Ghi nhận**. Cần có nhà cung cấp, ngày hóa đơn, ít nhất một dòng hàng; mỗi dòng cần sản phẩm, số lượng và thành tiền. Nếu để trống thành tiền, phải có đủ số lượng và đơn giá để ứng dụng tính. Nếu còn lỗi, sửa theo thông báo rồi bấm lại.
7. Hóa đơn chuyển sang **Hóa đơn đã ghi nhận** và các dòng hàng xuất hiện trong báo cáo. Ứng dụng không tự ghi nhận hóa đơn.

### Mở lại để sửa

Trong **Sổ hóa đơn**, mở hóa đơn thuộc **Hóa đơn đã ghi nhận**, rồi bấm **Mở lại để chỉnh sửa**. Hóa đơn trở về **Nháp** và các dòng hàng tạm rời báo cáo, kể cả tệp Excel xuất sau đó. Sửa, **Lưu nháp** nếu cần, rồi **Ghi nhận** lại khi đã kiểm tra xong.

### Lọc dòng hàng và xuất Excel

1. Bấm **Dòng hàng** để mở **Dòng hàng đã ghi nhận**. Mặc định trang hiển thị tháng hiện tại.
2. Mở **Bộ lọc** trên điện thoại nếu đang thu gọn. Chọn **Năm**, **Tháng** rồi bấm **Áp dụng tháng**; hoặc dùng **Tháng này**, **Tháng trước**.
3. Để lọc theo khoảng ngày, nhập **Từ ngày**, **Đến ngày**. Có thể chọn **Nhà cung cấp**, **Sản phẩm** và nhập **Tìm nhanh**, rồi bấm **Lọc**. Kiểm tra **Khoảng ngày** và **Tổng thành tiền** trên trang. Sửa ngày nếu trang báo khoảng ngày không hợp lệ.
4. Bấm liên kết trong cột **Hóa đơn** để đối chiếu bản ghi. Bấm **Tải Excel (.xlsx)** để tải các dòng theo bộ lọc đang áp dụng. Excel không thay thế bản sao lưu vì không chứa ảnh gốc và toàn bộ dữ liệu ứng dụng.

## Cập nhật và đổi cấu hình

Tại thư mục dự án, tải mã mới rồi dựng lại container:

```sh
git pull --ff-only
docker compose up --build -d
```

Thao tác này giữ `.env` và thư mục `data/`. Đọc ghi chú phát hành để biết thay đổi cấu hình trước khi khởi động lại. Không xóa `data/` khi cập nhật.

Để đổi mật khẩu, chạy lại lệnh Docker Compose tạo mật khẩu ở bước cài đặt. Thay dòng `APP_PASSWORD_HASH=` trong `.env`. Nếu cần đăng xuất mọi phiên cũ, tạo và thay cả `SECRET_KEY`. Sau khi đổi `.env`, áp dụng cấu hình bằng:

```sh
docker compose up --build -d
```

## Sao lưu dữ liệu

Cơ sở dữ liệu và ảnh gốc nằm trong `./data`. Chọn lúc không tải hoặc sửa hóa đơn, dừng ứng dụng rồi sao chép toàn bộ thư mục để bản sao nhất quán:

```sh
docker compose stop app
cp -a data "data-backup-$(date +%Y%m%d-%H%M%S)"
docker compose start app
```

Chỉ khởi động lại sau khi lệnh sao chép hoàn tất thành công. Cất bản sao ở nơi an toàn ngoài máy chạy ứng dụng. Sao lưu riêng `.env` tại nơi bảo mật để có thể phục hồi cấu hình; tệp chứa khóa ký phiên và khóa API. Không đưa `.env` vào Git hoặc lưu công khai cùng bản sao dữ liệu.

## Phục hồi dữ liệu

Phục hồi sẽ đưa ứng dụng về dữ liệu tại thời điểm sao lưu. Chọn đúng bản sao và chép nó về máy trước. Dùng phiên bản ứng dụng tương ứng với bản sao nếu đang phục hồi sang máy mới; tạo `.env` theo phần cài đặt hoặc phục hồi bản cấu hình riêng đã giữ an toàn.

1. Chạy trong thư mục dự án. Đặt `backup_dir` thành đường dẫn bản sao thực tế; tên dưới đây chỉ là ví dụ. Kiểm tra bên trong có `invoices.sqlite3` và thư mục `invoices/` chứa ảnh của các hóa đơn đã tải trước khi dừng ứng dụng:

   ```sh
   backup_dir="./data-backup-20261212-090000"
   ls -la "$backup_dir"
   ```

2. Dừng ứng dụng. Nếu `data/` hiện có, chuyển nó sang tên khác để giữ dữ liệu trước phục hồi. Nếu máy mới chưa có `data/`, bỏ qua lệnh `mv`:

   ```sh
   docker compose stop app
   mv data "data-before-restore-$(date +%Y%m%d-%H%M%S)"
   ```

3. Sao chép bản sao vào `data/`. Thư mục đích `data/` phải chưa tồn tại để tránh chép lồng thư mục. Chỉ chạy lệnh khởi động sau khi sao chép thành công:

   ```sh
   cp -a "$backup_dir" data
   docker compose up --build -d
   docker compose ps
   ```

4. Mở `/health`, đăng nhập, kiểm tra cả **Nháp** và **Hóa đơn đã ghi nhận**. Đối chiếu một số hóa đơn với thông tin đã biết: nhà cung cấp, số hóa đơn, ngày, số dòng và số tiền. Mở **Dòng hàng**, chọn đúng khoảng ngày và kiểm tra tổng cùng tệp **Tải Excel (.xlsx)**.
5. Mở các hóa đơn mẫu, kiểm tra ảnh hiển thị và dùng **Tải ảnh gốc**. So sánh tệp tải với ảnh gốc đã giữ trước sao lưu, không so với ảnh JPEG hiển thị đã chuyển đổi. Có thể so sánh hai tệp bằng:

   ```sh
   cmp "/path/to/original-before-backup.HEIC" "/path/to/downloaded-original.HEIC"
   ```

   Thay hai đường dẫn bằng tệp thực tế. `cmp` không in gì và trả mã 0 nếu hai tệp giống từng byte. Giữ bản sao và `data-before-restore-...` cho đến khi kiểm tra xong. Nếu kiểm tra thất bại, dừng `app` trước khi chuyển đổi lại thư mục dữ liệu; không chép đè dữ liệu khi ứng dụng đang chạy.

## Chạy kiểm thử

Kiểm thử dùng cơ sở dữ liệu tạm và bộ trích xuất giả, không gọi DeepSeek:

```sh
docker compose run --rm --build test
```

Ghi nhận ngày 2026-12-11: **66 kiểm thử đạt**. Đây là kết quả tại thời điểm đó. Ghi nhận kiểm tra DeepSeek thủ công nằm bên dưới.

## Ghi nhận kiểm tra DeepSeek thủ công

Kiểm thử tự động không gửi dữ liệu đến DeepSeek. Lần kiểm tra toàn bộ luồng thủ công ngày 2026-12-11 dùng khóa API trong `.env` và ảnh điện thoại `IMG_6913.HEIC`. Tải ảnh trả HTTP 303, trạng thái trích xuất là `done`, trang rà soát hóa đơn và ảnh JPEG đều trả HTTP 200. Không ghi khóa API hoặc nội dung hóa đơn tại đây.

## Cấu hình

Docker Compose đọc các biến sau từ `.env`:

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `APP_PASSWORD_HASH` | — | Giá trị băm scrypt do lệnh tạo mật khẩu ở trên sinh ra. |
| `SECRET_KEY` | — | Khóa ký cookie, ít nhất 32 ký tự. |
| `DEEPSEEK_API_KEY` | trống | Khóa API; để trống nếu nhập hóa đơn thủ công. |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | Địa chỉ API tương thích OpenAI. |
| `DEEPSEEK_MODEL` | `deepseek-flash` | Tên mô hình, có thể đổi trong `.env`. |
| `COOKIE_SECURE` | `auto` | `auto`, `true` hoặc `false`; `auto` bật cookie Secure khi dùng HTTPS qua proxy được tin cậy. |
| `SESSION_DAYS` | `30` | Thời hạn phiên đăng nhập, từ 1 đến 365 ngày. |
| `MAX_UPLOAD_MB` | `20` | Giới hạn dung lượng một ảnh, từ 1 đến 1024 MB. |
| `APP_PORT` | `8000` | Cổng trên máy chạy ứng dụng. |
| `APP_BIND` | `127.0.0.1` | Địa chỉ lắng nghe; giữ địa chỉ nội bộ khi Cloudflare Tunnel chạy cùng máy. |

Compose gắn `./data` vào `/app/data` và đặt `DATA_DIR=/app/data` trong container. Sao lưu toàn bộ thư mục này để giữ cơ sở dữ liệu cùng ảnh gốc.
