# Đặc Tả API — `ai-service`

> [!NOTE]
> Tài liệu tương tác Swagger UI luôn khả dụng tại `/docs`. Tất cả endpoint dưới `/api/v1/*` đều yêu cầu xác thực bằng `ADMIN_API_KEY` thông qua header `X-API-Key: <key>` hoặc `Authorization: Bearer <key>`.

---

## 1. Hệ thống (Công khai, không yêu cầu Auth)

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/health` | Kiểm tra liveness của service (`status`, `service`, `env`, `version`) |
| `GET` | `/ready` | Kiểm tra readiness thực tế (PostgreSQL `SELECT 1`, Redis `PING`, S3 `head_bucket`); trả `200` hoặc `503` |
| `GET` | `/docs` | Swagger UI (OpenAPI) |

---

## 2. Dịch vụ AI (Thống nhất theo `service_code`)

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/api/v1/services/{service_code}/configs` | Lấy danh sách cấu hình (`service_configs`) của dịch vụ (lọc tùy chọn `active_only`), kèm `provider` rút gọn |
| `PATCH` | `/api/v1/services/{service_code}/model` | Cập nhật nhanh `provider_id`, `model`, `default_thinking` (và merge `config`) cho cấu hình mặc định hoặc `config_code` chỉ định |
| `POST` | `/api/v1/services/{service_code}/run` | **Chạy ngay đồng bộ (`200 OK`)**: gọi trực tiếp `BaseAIService` trong `SERVICE_REGISTRY`, lưu `Job` + `JobLog` và trả kết quả ngay |
| `POST` | `/api/v1/services/{service_code}/jobs` | **Tạo job hàng đợi (`202 Accepted`)**: nhận JSON `input` (`file_url` hoặc `file_base64` cho `ocr`), ghi `Job(status="queued")` + `outbox_events(job.enqueue)` trong cùng 1 transaction DB |

---

## 3. Tra cứu & Quản lý Jobs

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/api/v1/jobs` | Danh sách lịch sử job có phân trang (`limit`, `offset`) và bộ lọc (`service_code`, `status`, `external_id`), trả `{items, total, limit, offset}` |
| `GET` | `/api/v1/jobs/{job_id}` | Xem chi tiết job kèm danh sách `logs` |
| `GET` | `/api/v1/jobs/{job_id}/logs` | Lấy riêng danh sách `job_logs` của một job |
| `GET` | `/api/v1/jobs/{job_id}/images/{filename}` | Đọc và trả ảnh cắt trực tiếp từ S3 (`{S3_OCR_IMAGES_PREFIX}/{job_id}/{filename}`) — tương thích ngược cho `backend-service` |
| `DELETE` | `/api/v1/jobs/{job_id}` | Xóa job và tự động dọn sạch `job_logs` liên quan (No-FK). Truyền `?delete_storage_objects=true` để xóa thêm ảnh cắt trên S3 |

---

## 4. Quản trị cấu hình (Bảo vệ bởi `ADMIN_API_KEY`)

| Method | Path | Mô tả |
|---|---|---|
| `GET/POST/PATCH/DELETE` | `/api/v1/providers` | Quản lý nhà cung cấp AI & API Key (API Key được mã hóa Fernet, chỉ trả `key_hint` và `has_api_key`; từ chối xóa `409` nếu còn `service_configs` tham chiếu) |
| `GET/POST/PATCH/DELETE` | `/api/v1/service-configs` | Quản lý cấu hình chi tiết cho từng `service_code` / `code` (khi xóa tự gỡ `service_config_id` trên `jobs` về `NULL`) |
| `GET/POST/PATCH/DELETE` | `/api/v1/webhooks` | Quản lý callback URL và secret cho webhook (chỉ trả `has_secret`) |
| `GET` | `/api/v1/outbox` | Tra cứu sự kiện `outbox_events` (`status`, `event_type`, `aggregate_id`, `limit`, `offset`) |
| `GET` | `/api/v1/outbox/{event_id}` | Xem chi tiết 1 sự kiện outbox |
| `POST` | `/api/v1/outbox/{event_id}/retry` | Retry thủ công 1 sự kiện `failed`/`pending` (từ chối `409` nếu đang `processing` hoặc đã `processed`) |

---

## 5. Quy ước Webhook gửi về Backend

- **Sự kiện hỗ trợ:** `job.completed`, `job.failed`
- **Header xác thực:** `X-Webhook-Signature: sha256=<hex_digest>` được tạo bằng HMAC-SHA256 từ `secret` và raw request body (`app/core/security.py::sign_webhook_payload`).
- **Trạng thái giao hàng (`jobs.webhook_status`):** `pending` \| `delivered` \| `failed` \| `null` (nếu job chạy đồng bộ qua `/run` hoặc chưa có webhook active).
