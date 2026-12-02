# Luồng xử lý kỹ thuật của website Quản lý hóa đơn

Tài liệu dành cho người đọc mã nguồn. Ví dụ xuyên suốt là tải ảnh hóa đơn, đối chiếu một dòng hàng, ghi nhận hóa đơn và kiểm tra dòng đó trong báo cáo.

## 1. Một yêu cầu đi qua những đâu?

```mermaid
flowchart LR
    B["Trình duyệt · React"] --> W["web · Nginx"]
    W -->|" /api/* "| A["api · FastAPI"]
    A <--> D[("db · PostgreSQL")]
    A --> S[("Volume ảnh riêng")]
    J["worker · python -m app.worker"] <--> D
    J --> S
    J --> T["Tesseract cục bộ"]
    J -.-> O["OpenAI khi được cấu hình và cho phép"]
```

- **React** đăng ký màn hình trong [App.tsx](../frontend/src/App.tsx). Các màn hình dùng [useBusinessApi](../frontend/src/businessUi.tsx) để gọi `/api`, đính kèm CSRF khi ghi và xử lý phiên hết hạn.
- **Nginx** phục vụ bản build React và chuyển tiếp `/api/` sang FastAPI. Chẳng hạn, router trong `intake.py` khai báo tiền tố `/api` và route `/assets/upload`, nên đường dẫn đầy đủ là `/api/assets/upload`. Xem [default.conf](../infrastructure/nginx/default.conf) và [compose.yaml](../compose.yaml).
- **FastAPI** lắp các router trong `create_app()`. Router kiểm tra dữ liệu HTTP và mở transaction. Các module nghiệp vụ kiểm tra trạng thái, xử lý dữ liệu và ghi audit. Xem [main.py](../backend/app/main.py).
- **PostgreSQL** giữ hóa đơn, danh mục, lịch sử, tin nhắn và hàng đợi. Ảnh gốc nằm trên volume riêng. **Worker** hỏi PostgreSQL để nhận việc và chạy từng job. Xem [worker.py](../backend/app/worker.py) và [storage.py](../backend/app/core/storage.py).

### Bản đồ thư mục trong `backend/app`

| Thư mục | Trách nhiệm |
| --- | --- |
| `core/` | Cấu hình, kết nối PostgreSQL, phiên đăng nhập, lưu trữ ảnh và cài đặt vận hành. |
| `invoices/` | Danh mục, hóa đơn, dòng hàng, đối chiếu, ghi nhận và các API tương ứng. |
| `ingestion/` | Nhận ảnh, hàng đợi, đánh thức worker, tiền xử lý ảnh, OCR và trích xuất. |
| `conversation/` | Tin nhắn, API chat và thực thi job tra cứu do người dùng gửi qua chat. |
| `reporting/` | Công cụ tra cứu, tổng hợp số liệu và API báo cáo. |

Ở cấp gốc, `main.py` khởi tạo FastAPI, `worker.py` điều phối hai hàng đợi, `owner.py` tạo tài khoản và `backup_assets.py` phục vụ sao lưu, khôi phục.

## 2. Đăng nhập và bảo vệ thao tác ghi

`App.signIn()` gửi `POST /api/auth/login`. Backend gọi `auth.login()` để xác minh mật khẩu, tạo phiên và lưu giá trị băm của token. Trình duyệt nhận cookie phiên, còn React nhận CSRF token để gửi ở header `X-CSRF-Token`. Khi tải lại trang, `GET /api/auth/me` khôi phục ngữ cảnh đăng nhập. Khi đăng xuất, server thu hồi phiên. Xem [App.tsx](../frontend/src/App.tsx), [main.py](../backend/app/main.py) và [auth.py](../backend/app/core/auth.py).

Hai cơ chế thường gặp khi đọc mã ghi dữ liệu:

| Cơ chế | Tác dụng |
| --- | --- |
| `If-Match: "N"` | Client cho biết phiên bản hóa đơn đang sửa. Backend khóa bản ghi và kiểm tra phiên bản. Một tab dùng phiên bản cũ nhận HTTP 412 và cần tải lại. Hóa đơn và các dòng hàng dùng phiên bản của hóa đơn cha. |
| `Idempotency-Key` | Được dùng với tải ảnh, gửi chat, thử lại và các lệnh đối chiếu hoặc ghi nhận cần chống lặp. Cùng khóa và cùng yêu cầu có thể trả lại kết quả đã lưu. Dùng lại khóa với nội dung khác có thể trả HTTP 409. |

Đọc `business.checked_row()`, `business.audit()` và `review_routes.request_identity()` để thấy kiểm tra phiên bản, lịch sử và phát lại yêu cầu. Xem [business.py](../backend/app/invoices/business.py) và [review_routes.py](../backend/app/invoices/review_routes.py).

## 3. Danh mục, bản nháp và dòng hàng

| Chức năng | Từ màn hình đến mã xử lý |
| --- | --- |
| Sản phẩm và nhà cung cấp | `Catalog` trong `Explorer.tsx` gọi các route `/products` và `/suppliers`. `business.save_catalog()` lưu danh mục. `add_unit()` tạo quy cách và `add_mapping()` lưu liên kết giữa mã/tên hàng của nhà cung cấp với sản phẩm và đơn vị tương ứng. |
| Tạo hoặc sửa bản nháp | `InvoiceEditor` gọi `POST /invoices` hoặc `PATCH /invoices/{id}`. `business_routes` chuyển dữ liệu cho `business.save_invoice()` để lưu đầu hóa đơn. |
| Thêm hoặc sửa dòng hàng | `LineEditor` gọi `POST /invoices/{id}/items` hoặc `PATCH /invoice-items/{id}`. Trong cùng transaction, route kiểm tra hóa đơn cha, gọi `save_item()`, tăng phiên bản hóa đơn và gọi `review.synchronize()`. |
| Đính kèm ảnh thủ công | `Evidence` gửi ảnh vào route trang hóa đơn. Đây là đường lưu chứng từ. Khi muốn đọc ảnh đã gắn, dùng thao tác **Xử lý ảnh hóa đơn** để đưa ảnh vào hàng đợi. |

Trong `save_item()`, tìm `calculate_quantity()` để xem số lượng quy đổi được tính từ số lượng từng thành phần và hệ số tương ứng. Hệ số đã dùng được lưu cùng dữ liệu dòng hàng để một thay đổi quy cách sau này vẫn giữ nguyên lịch sử. Các trường in trên hóa đơn được giữ bên cạnh giá trị đã xác nhận. Dữ liệu tiền và số lượng dùng `Decimal` trong Python, `NUMERIC` ở PostgreSQL và chuỗi thập phân khi truyền JSON.

Mở [Explorer.tsx](../frontend/src/Explorer.tsx), [business_routes.py](../backend/app/invoices/business_routes.py), [business_schemas.py](../backend/app/invoices/business_schemas.py) và [business.py](../backend/app/invoices/business.py).

## 4. Tải ảnh và chạy OCR

```mermaid
flowchart TD
    A["React gửi ảnh và nhóm trang"] --> B["FastAPI kiểm tra file và vùng cắt"]
    B -->|"Không hợp lệ"| X["Trả lỗi cho trình duyệt"]
    B -->|"Hợp lệ"| C[("Volume riêng · lưu ảnh gốc theo SHA-256")]
    C --> D[("PostgreSQL · lưu metadata, hóa đơn, trang và job")]
    D --> E["API trả 202 cùng invoice_id và job_id"]
    D --> F["Worker nhận job và giữ lease"]
    F --> G["Mở ảnh gốc và tạo ảnh xử lý cho từng trang"]
    G --> H["Tesseract đọc chữ và trả TSV"]
    H --> I["Dựng hàng, ô chữ và tọa độ trên ảnh gốc"]
    I --> J["Trích xuất bằng AI nếu chế độ và quyền cho phép"]
    J --> K["Kiểm tra lại lease và phiên bản hóa đơn"]
    K -->|"Còn hiệu lực"| L[("Lưu kết quả · hóa đơn cần kiểm tra")]
    K -->|"Job đã cũ"| M["Bỏ kết quả của lượt xử lý"]
    G -.->|"Lỗi xử lý cục bộ"| N["Xếp lại job nếu còn lượt, hoặc báo lỗi"]
    H -.->|"Lỗi hoặc timeout"| N
```

Sơ đồ mô tả luồng **Ưu tiên OCR**. **Chỉ OCR cục bộ** bỏ bước gọi AI. **Chỉ đọc ảnh bằng AI** bỏ bước Tesseract và chỉ gửi ảnh khi cấu hình cùng sự đồng ý cho phép.

### 4.1. Từ request tải ảnh đến kết quả worker

1. **Gửi ảnh.** `IntakeEditor` ở màn hình hóa đơn hoặc `Conversation.send()` ở Chat gửi multipart tới `POST /api/assets/upload`. Request chứa file, thứ tự trang và nhóm hóa đơn. Chat gửi thêm `chat_session_id`.
2. **Lưu gốc và tạo job.** `intake.prepare()` kiểm tra ảnh, nhóm và kích thước. `OriginalStorage.store_original()` lưu ảnh theo SHA-256. Trong transaction PostgreSQL, intake lưu metadata ảnh, tạo bản nháp, nối các trang và gọi `processing.enqueue()`. Nếu tải từ Chat, cùng transaction lưu các liên kết tin nhắn. API trả 202 cùng ID hóa đơn và job.
3. **Nhận việc.** `processing.claim()` nhận job đủ điều kiện và cấp lease kèm token. `worker.run_job()` gia hạn lease trong lúc gọi `extraction.process_document()`. OCR và gọi nhà cung cấp chạy bên ngoài transaction nhận job. Job giữ phiên bản hóa đơn và ảnh chụp thông tin trang tại thời điểm xếp hàng.
4. **Đọc từng trang.** `TesseractProvider.recognize()` gọi `prepare_image()` để cắt, xoay, thu nhỏ, tăng tương phản và chỉnh nghiêng. Sau đó tiến trình con chạy `tesseract page.png stdout -l vie+eng --psm 6 tsv` với timeout 30 giây. `reconstruct()` dựng các hàng chữ và đổi tọa độ về ảnh gốc.
5. **Trích xuất và lưu kết quả.** `process_document()` có thể gọi mô hình để đề xuất trường dữ liệu từ chữ đã lọc. Việc gửi ảnh cần cấu hình quyền và sự đồng ý trên job. `processing.finish()` kiểm tra lại lease, trạng thái và phiên bản trước khi ghi `ocr_runs` và `extraction_runs`, rồi chuyển hóa đơn sang `needs_review` nếu thành công. Lỗi xử lý cục bộ có thể được xếp lại với thời gian chờ hoặc chuyển sang `failed` khi hết lượt.

API nhận 1–10 ảnh JPEG, PNG, WebP hoặc HEIC/HEIF, tối đa 12 MiB mỗi ảnh, 48 MiB cả lượt và 20 triệu điểm ảnh mỗi ảnh. `image_details()` kiểm tra định dạng thực, số khung và thử giải mã để phát hiện ảnh hỏng. Với nhiều file, người dùng phải xác nhận thứ tự và nhóm. Mỗi nhóm tạo một hóa đơn và một job. Chẳng hạn, hai ảnh đặt trong cùng nhóm trở thành trang 1 và 2 của cùng một hóa đơn. File có cùng nội dung có thể dùng lại bản gốc theo SHA-256, còn mỗi trang giữ riêng thứ tự, góc xoay và vùng cắt.

#### Khi nào worker thức dậy?

Compose khởi động một tiến trình worker dùng chung cho OCR và truy vấn AI trong chat. Nếu cửa hàng vài ngày mới tải ảnh, tiến trình Python và một kết nối lắng nghe vẫn tồn tại trong thời gian đó. Cơ chế đánh thức giúp giảm số lần truy vấn hàng đợi lúc rảnh. Tesseract chỉ khởi chạy khi worker cần đọc một trang. [Cấu hình Compose](../compose.yaml)

| Điểm cập nhật trong mã | Điều xảy ra |
| --- | --- |
| [worker_queue.py](../backend/app/ingestion/worker_queue.py) · `open_listener()`, `wait_for_work()` | Đăng ký `LISTEN invoice_worker_jobs` trên kết nối riêng. Khi hết việc, chờ tín hiệu, hạn thử lại hoặc hạn lease gần nhất. Quét dự phòng sau tối đa 5 phút. |
| [processing.py](../backend/app/ingestion/processing.py) · `enqueue()` | Tải ảnh mới và yêu cầu xử lý lại đều đi qua hàm này. Hàm ghi job rồi gọi `notify_worker()` trong cùng transaction. PostgreSQL chỉ chuyển tín hiệu sau khi commit. |
| [chat_routes.py](../backend/app/conversation/chat_routes.py) · nhánh `body.hosted_query` | Khi API thêm một tác vụ vào `chat_query_jobs`, nó cũng báo cho cùng worker. |
| [worker.py](../backend/app/worker.py) · `main()` | Đăng ký lắng nghe rồi kiểm tra cả hai hàng đợi. Nếu API đã lưu job lúc worker mất kết nối, worker có thể lấy job ngay sau khi kết nối lại. |

#### Vì sao một worker vẫn dùng lease cho OCR?

`status = 'queued'` cho biết job đang chờ. Khi nhận job, `claim()` chuyển trạng thái sang `running` và cấp **lease**, tức quyền xử lý job có thời hạn. Nếu container bị dừng ngay sau bước này, trạng thái trong PostgreSQL vẫn là `running`. Worker dùng thời hạn lease để biết lúc nào có thể nhận lại job bị gián đoạn. [Hàm claim và renew](../backend/app/ingestion/processing.py)

| Thời điểm minh họa | Điều xảy ra với một hóa đơn |
| --- | --- |
| 09:00:00 | Worker nhận job, được cấp token A với hạn 09:00:40. Transaction nhận job kết thúc và worker bắt đầu OCR. |
| 09:00:10 | Luồng phụ gia hạn bằng token A. Hạn mới là 09:00:50. Mỗi lần gia hạn thành công cho phép xử lý thêm 40 giây tính từ lúc gia hạn. |
| 09:00:15 | Giả sử container dừng giữa trang thứ hai. Việc gia hạn cũng dừng. |
| Từ 09:00:50 | Khi worker hoạt động trở lại, job đã hết lease và có thể được nhận lại nếu còn lượt thử và phiên bản hóa đơn còn phù hợp. Lượt mới nhận token B và đọc lại từ trang đầu. |

Trước khi lưu kết quả, `finish()` kiểm tra trạng thái job, token, thời hạn lease và phiên bản hóa đơn. Nếu lượt A chỉ bị treo tạm thời rồi tiếp tục sau khi lượt B đã nhận job, PostgreSQL từ chối kết quả mang token A. Trong thời gian cửa hàng không có ảnh, worker chỉ cập nhật tệp heartbeat khoảng 10 giây một lần để Docker kiểm tra sức khỏe. Việc gia hạn lease trong PostgreSQL chỉ chạy khi có job OCR đang xử lý. [Luồng gia hạn](../backend/app/worker.py) · [Kiểm tra trước khi lưu](../backend/app/ingestion/processing.py)

### 4.2. Worker biến một trang thành chữ và tọa độ như thế nào?

| Hàm | Đầu vào và đầu ra |
| --- | --- |
| `prepare_image()` | Mở ảnh gốc từ volume bằng Pillow. Cắt theo `crop_bbox`, chuyển sang ảnh xám, áp dụng hướng EXIF rồi xoay theo lựa chọn người dùng. Thu nhỏ để cạnh dài tối đa 3.200 px, tăng tương phản và gọi `deskew()` để chỉnh nghiêng. Kết quả gồm ảnh đã xử lý và ma trận biến đổi tọa độ. |
| `TesseractProvider.recognize()` | Ghi ảnh đã xử lý thành PNG trong thư mục tạm. Chạy Tesseract với bộ ngôn ngữ Việt và Anh. Đọc TSV từ stdout, gồm chữ, vị trí và độ tin cậy của từng từ. Thư mục tạm được dọn khi rời khối xử lý. |
| `reconstruct()` | Gom từ có vị trí dọc gần nhau thành hàng. Trong từng hàng, dùng khoảng cách ngang để ước lượng ranh giới giữa các ô. Dùng ma trận nghịch đảo để đưa khung chữ về hệ tọa độ ảnh gốc. Cách gom này có thể gộp hoặc tách sai cột khi bố cục phức tạp. |
| `process_document()` | Đánh dấu trang đọc yếu khi có ít hơn 6 từ hoặc độ tin cậy trung bình dưới 65. Trong chế độ ưu tiên OCR, code có thể gửi phần chữ đã lọc để trích xuất. Khi kết quả yếu hoặc lượt trích xuất có vấn đề, code có thể xét phương án đọc ảnh theo cấu hình và quyền. |

Ví dụ, worker có thể đọc một hàng thành ba ô `Nước suối | 2 thùng | 240.000`, với mã như `p1-r7` tương ứng hàng thứ 7 do OCR dựng trên trang 1. Tọa độ `bbox` cho biết vùng chứa hàng trên ảnh gốc để đối chiếu. Chuỗi `2 thùng` chưa xác định được số chai và `240.000` vẫn cần được đối chiếu với chứng từ trước khi ghi vào dòng mua hàng.

### 4.3. Kết quả nằm ở đâu?

| Nơi lưu | Dữ liệu |
| --- | --- |
| Volume ảnh riêng | Nội dung file gốc. PostgreSQL lưu khóa tra cứu ảnh. |
| `invoice_pages` | Liên kết hóa đơn với ảnh, số trang, góc xoay và vùng cắt. |
| `processing_jobs` | Trạng thái, số lượt thử, phiên bản hóa đơn, thông tin trang của lượt xử lý và lease của worker. |
| `ocr_runs` | Chữ OCR, hàng và ô ước lượng, tọa độ, độ tin cậy, cấu hình và thời gian OCR của từng trang. |
| `extraction_runs` | Kết quả và phát hiện của từng lượt xử lý cục bộ hoặc trích xuất bằng AI. |

Hóa đơn và dữ liệu OCR được lưu riêng. Một giá trị nhận dạng như đơn giá là đề xuất cho bước đối chiếu. API chỉ áp dụng thay đổi nghiệp vụ qua thao tác chỉnh sửa hoặc xác nhận hợp lệ.

Đọc theo thứ tự [intake.py](../backend/app/ingestion/intake.py) → [processing.py](../backend/app/ingestion/processing.py) → [worker.py](../backend/app/worker.py) → [extraction.py](../backend/app/ingestion/extraction.py) → [ocr.py](../backend/app/ingestion/ocr.py).

## 5. Đối chiếu, ghi nhận và hủy

1. **Sinh mục đối chiếu.** `review.issues()` kiểm tra bản nháp, dữ liệu đã trích xuất, liên kết danh mục, số tiền và dấu hiệu trùng. `synchronize()` lưu mục theo ID hóa đơn, phiên bản và mã vấn đề. Mục cũ không còn phù hợp được đánh dấu `superseded`. `ReviewCenter` lấy danh sách bằng `GET /reviews`.
2. **Giải quyết một mục.** `ReviewAnswer` gửi `POST /reviews/{id}/resolve`. `review_actions.apply_resolution()` kiểm tra phiên bản và mục được chọn, áp dụng thao tác được phép rồi cập nhật các mục còn lại.
3. **Ghi nhận.** `InvoiceReview.check()` gửi `POST /invoices/{id}/commit` khi người dùng chọn ghi nhận. Route gọi `review.publish()`. Hàm khóa các bản ghi liên quan, kiểm tra lại các mục bắt buộc và trùng lặp, lưu chứng cứ đã xác nhận, rồi chuyển `ready` → `committed` trong transaction. Nếu còn mục chặn, API trả HTTP 409 với danh sách mục cần xử lý.
4. **Hủy ghi nhận.** `POST /invoices/{id}/void` kiểm tra phiên bản và trạng thái `committed`, sau đó lưu lý do, thời điểm và audit khi chuyển sang `voided`. Dữ liệu và chứng từ lịch sử vẫn tra cứu được.

Luồng thường gặp của hóa đơn tải ảnh là `uploaded → processing → needs_review → ready → committed`. Lệnh ghi nhận có thể đưa hóa đơn qua `ready` và `committed` trong cùng transaction. Hóa đơn nhập tay bắt đầu ở `needs_review`.

Mở [review_routes.py](../backend/app/invoices/review_routes.py), [review_actions.py](../backend/app/invoices/review_actions.py) và [review.py](../backend/app/invoices/review.py).

## 6. Chat gửi ảnh, trả lời đối chiếu và tra cứu

| Hành động | Cách backend xử lý |
| --- | --- |
| Gửi ảnh | Dùng chung endpoint upload và cùng hàng đợi OCR. `chat.add_upload()` lưu tin nhắn và liên kết job. `chat.refresh_upload_reply()` cập nhật phản hồi theo trạng thái xử lý. |
| Trả lời mục đối chiếu | `POST /chat/sessions/{id}/messages` nhận ID hóa đơn, phiên bản và danh sách mục. `chat.answer_text()` và `clarify()` diễn giải mẫu câu được hỗ trợ để tạo đề xuất. Khi bấm áp dụng, endpoint `.../messages/{message_id}/confirm` gọi `chat.confirm_proposal()` để xử lý trong luồng đối chiếu chung. |
| Tra cứu bằng bộ lọc | Request chứa `query.name` và `query.arguments`. `query_tools.execute()` kiểm tra tên công cụ và tham số rồi truy vấn dữ liệu nội bộ. |
| Tra cứu qua mô hình | Request gửi chế độ tra cứu qua mô hình và đưa tác vụ vào `chat_query_jobs`. Worker xử lý xen kẽ với OCR, lọc nội dung, kiểm tra ngân sách rồi có thể gọi mô hình để chọn công cụ. Công cụ và truy vấn dữ liệu chạy trên máy chủ bằng tham số đã kiểm tra. |

`Conversation.watch()` mở `EventSource` tới endpoint stream. SSE chuyển tiến độ và nội dung phản hồi đã lưu đến trình duyệt. Khi kết nối lại, API đọc lại tin nhắn theo ID hiện có; việc nhận lại sự kiện không tạo job mới.

Mở [Chat.tsx](../frontend/src/Chat.tsx), [chat_routes.py](../backend/app/conversation/chat_routes.py), [chat.py](../backend/app/conversation/chat.py), [query_tools.py](../backend/app/reporting/query_tools.py) và [query_worker.py](../backend/app/conversation/query_worker.py).

## 7. Dashboard, báo cáo và cài đặt

- **Trang chủ và Báo cáo.** `Reports` gọi `GET /dashboard` hoặc `GET /reports/purchases`. `reports.condition()` áp dụng điều kiện `committed` cùng các bộ lọc. `reports.records()` lấy các dòng và `reports.summary()` tổng hợp số liệu. Khi lọc theo sản phẩm, tổng tiền lấy từ các dòng khớp. `reports.weighted()` lấy tổng tiền chia tổng số lượng quy đổi, thay vì lấy trung bình các đơn giá hiển thị. Xem [Reports.tsx](../frontend/src/Reports.tsx), [report_routes.py](../backend/app/reporting/report_routes.py) và [reports.py](../backend/app/reporting/reports.py).
- **Xuất file.** `GET /exports/purchases` dùng cùng phạm vi báo cáo và đọc một snapshot nhất quán. Route giới hạn tối đa 10.000 dòng. XLSX giữ giá trị tiền và số lượng dưới dạng văn bản để bảo toàn chữ số. Xem [report_routes.py](../backend/app/reporting/report_routes.py).
- **Cài đặt.** `Operations` gọi `GET /settings` để xem cấu hình và trạng thái, hoặc `PATCH /settings` với phiên bản hiện tại. Worker đọc cấu hình có hiệu lực cho từng job. Khóa OpenAI lấy từ môi trường worker. Các lần gọi AI qua cơ chế kiểm tra và giữ trước ngân sách. Xem [Operations.tsx](../frontend/src/Operations.tsx), [operations.py](../backend/app/core/operations.py) và [extraction.py](../backend/app/ingestion/extraction.py).

## 8. Tự lần theo một hóa đơn khi đọc code

1. Trong DevTools → **Network**, tìm `POST /api/assets/upload`. Ghi lại `documents[].invoice_id` và `documents[].job_id`.
2. Dùng ID để đối chiếu đường lưu dữ liệu trong mã. `invoices` là đầu hóa đơn, `invoice_pages` nối ảnh và thứ tự trang, `processing_jobs` giữ tiến độ, còn `ocr_runs` và `extraction_runs` giữ kết quả từng lượt xử lý.
3. Khi sửa một dòng, xem `If-Match`, phiên bản trả về và các mục đối chiếu mới. Đặt breakpoint ở `business.save_item()` và `review.synchronize()` nếu chạy backend trong môi trường phát triển.
4. Khi ghi nhận, đặt breakpoint ở `review.publish()`. Sau đó kiểm tra `reports.condition()` để thấy điều kiện giúp dòng đó xuất hiện trong báo cáo chính thức.

Tham khảo [sơ đồ dữ liệu](DATABASE.md), [hợp đồng API](API.md) và [hướng dẫn thao tác](HUONG_DAN_QUY_TRINH.md).
