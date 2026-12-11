# Invoice Manager

Ứng dụng quản lý hóa đơn nhập hàng cho một cửa hàng tại Việt Nam. Tải ảnh của một hóa đơn lên, để DeepSeek đề xuất dữ liệu vào bản nháp, kiểm tra rồi ghi nhận. Bảng hàng đã ghi nhận có thể lọc và xuất Excel.

## Yêu cầu

- Docker Desktop trên Mac, hoặc Docker Engine và Docker Compose trên máy chủ.
- Git để lấy mã nguồn và cập nhật.
- Khóa API DeepSeek để dùng trích xuất. Có thể bỏ trống và nhập hóa đơn thủ công.

## Cài đặt lần đầu

1. Lấy mã nguồn và vào thư mục dự án.

   ```sh
   git clone <địa-chỉ-repository>
   cd invoice_management
   ```

2. Tạo cấu hình cá nhân từ mẫu:

   ```sh
   cp .env.example .env
   ```

3. Tạo mật khẩu đăng nhập. Lệnh hỏi mật khẩu hai lần và in ra một dòng `APP_PASSWORD_HASH`:

   ```sh
   docker compose run --rm --no-deps app python -m app.password_hash
   ```

   Dán dòng vừa in vào `.env`, thay dòng `APP_PASSWORD_HASH=`. Không chia sẻ giá trị này.

4. Tạo khóa ký phiên đăng nhập:

   ```sh
   openssl rand -hex 32
   ```

   Dán kết quả vào `SECRET_KEY=` trong `.env`. Giữ khóa riêng tư; thay khóa sẽ đăng xuất mọi phiên hiện tại.

5. Mở `.env` và điền `DEEPSEEK_API_KEY=` nếu muốn bật trích xuất. Giữ `APP_BIND=127.0.0.1` để chỉ cho phép truy cập qua máy chủ hoặc Cloudflare Tunnel trên cùng máy. Đổi `APP_PORT` nếu cổng 8000 đã được dùng.

6. Khởi động ứng dụng:

   ```sh
   docker compose up --build -d
   ```

   Mở <http://127.0.0.1:8000> hoặc cổng đã đặt trong `APP_PORT`. Kiểm tra trạng thái bằng `docker compose ps` hoặc mở `/health`.

## Chạy kiểm thử

Kiểm thử dùng cơ sở dữ liệu tạm và bộ trích xuất giả; không gọi DeepSeek:

```sh
docker compose run --rm --build test
```

Kết quả ngày `2026-12-11`: **66 test đạt**. Bộ test dùng extractor giả, không gọi DeepSeek; kiểm tra DeepSeek thực tế được ghi ở mục bên dưới.

## Cập nhật

Trong thư mục dự án, lấy mã mới và dựng lại container:

```sh
git pull --ff-only
docker compose up --build -d
```

Lệnh cập nhật giữ nguyên `.env` và thư mục `data/`. Đọc ghi chú phát hành nếu có thay đổi cấu hình trước khi khởi động lại.

## Sao lưu dữ liệu

Cơ sở dữ liệu và ảnh gốc nằm trong `./data`. Dừng ứng dụng trước khi sao lưu để bản sao gồm dữ liệu nhất quán:

```sh
docker compose stop app
cp -a data "data-backup-$(date +%Y%m%d-%H%M%S)"
docker compose start app
```

Lưu bản sao ở nơi an toàn, tách khỏi máy chạy ứng dụng. Sao lưu cả `.env` trong một nơi lưu bí mật nếu cần khôi phục; file này chứa khóa đăng nhập và khóa API. Không đưa `.env` lên Git hoặc lưu chung công khai với bản sao dữ liệu.

## Kiểm tra DeepSeek thực tế

Bộ kiểm thử tự động không gửi dữ liệu đến DeepSeek. Kiểm tra thủ công đầu cuối ngày `2026-12-11` dùng khóa API trong `.env` và ảnh điện thoại `IMG_6913.HEIC`. Upload trả HTTP 303, trạng thái trích xuất là `done`, trang xem hóa đơn và ảnh JPEG đều trả HTTP 200. Khóa API và nội dung hóa đơn không được ghi vào tài liệu này.

## Cấu hình

Các biến được đọc từ `.env`:

| Biến | Mặc định | Mô tả |
| --- | --- | --- |
| `APP_PASSWORD_HASH` | — | Hash scrypt tạo bằng lệnh ở trên. |
| `SECRET_KEY` | — | Khóa ký cookie, tối thiểu 32 ký tự. |
| `DEEPSEEK_API_KEY` | rỗng | Khóa API; để trống để nhập thủ công. |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | Địa chỉ API tương thích OpenAI. |
| `DEEPSEEK_MODEL` | `deepseek-flash` | Tên model, có thể đổi trong `.env`. |
| `COOKIE_SECURE` | `auto` | `auto`, `true` hoặc `false`; `auto` bật cookie Secure khi dùng HTTPS qua proxy tin cậy. |
| `SESSION_DAYS` | `30` | Thời hạn phiên đăng nhập, từ 1 đến 365 ngày. |
| `MAX_UPLOAD_MB` | `20` | Dung lượng tối đa cho một ảnh. |
| `APP_PORT` | `8000` | Cổng trên máy chủ. |
| `APP_BIND` | `127.0.0.1` | Địa chỉ bind; giữ loopback khi dùng Cloudflare Tunnel trên cùng máy. |

Toàn bộ cơ sở dữ liệu và ảnh nằm trong `./data`. Không xóa thư mục này khi cập nhật.
