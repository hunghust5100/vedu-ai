# Đặc Tả API — `ai-service`

> [!NOTE]
> Tài liệu tương tác Swagger UI luôn khả dụng tại `/docs`. Tất cả endpoint dưới `/api/v1/*` đều yêu cầu xác thực bằng `ADMIN_API_KEY` thông qua header `X-API-Key: <key>` hoặc `Authorization: Bearer <key>`.

---

## 1. Hệ thống (Công khai, không yêu cầu Auth)

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/health` | Kiểm tra trạng thái sống của service (`status`, `service`, `env`, `version`) |
| `GET` | `/docs` | Swagger UI (OpenAPI) |

---

## 2. Dịch vụ AI (Thống nhất theo `service_code`)

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/api/v1/services/{service_code}/configs` | Lấy danh sách cấu hình (`service_configs`) của dịch vụ (lọc tùy chọn `active_only`), kèm `provider` rút gọn |
| `PATCH` | `/api/v1/services/{service_code}/model` | Cập nhật nhanh `provider_id`, `model`, `default_thinking` (và merge `config`) cho cấu hình mặc định hoặc `config_code` chỉ định |
| `POST` | `/api/v1/services/{service_code}/run` | **Chạy ngay đồng bộ (`200 OK`)**: gọi trực tiếp `BaseAIService` trong `SERVICE_REGISTRY`, lưu `Job` + `JobLog` và trả kết quả ngay |
| `POST` | `/api/v1/services/{service_code}/jobs` | **Tạo job hàng đợi (`202 Accepted`)**: nhận JSON `input`, lưu `Job` với `status="queued"` *(sẽ nối đẩy Redis Queue ở Bước 4)* |

---

## 3. Tra cứu & Quản lý Jobs

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/api/v1/jobs` | Danh sách lịch sử job có phân trang (`limit`, `offset`) và bộ lọc (`service_code`, `status`, `external_id`), trả `{items, total, limit, offset}` |
| `GET` | `/api/v1/jobs/{job_id}` | Xem chi tiết job kèm danh sách `logs` |
| `GET` | `/api/v1/jobs/{job_id}/logs` | Lấy riêng danh sách `job_logs` của một job |
| `DELETE` | `/api/v1/jobs/{job_id}` | Xóa job và tự động dọn sạch `job_logs` liên quan (No-FK) |

---

## 4. Quản trị cấu hình (Bảo vệ bởi `ADMIN_API_KEY`)

| Method | Path | Mô tả |
|---|---|---|
| `GET/POST/PATCH/DELETE` | `/api/v1/providers` | Quản lý nhà cung cấp AI & API Key (API Key được mã hóa Fernet, chỉ trả `key_hint` và `has_api_key`; từ chối xóa `409` nếu còn `service_configs` tham chiếu) |
| `GET/POST/PATCH/DELETE` | `/api/v1/service-configs` | Quản lý cấu hình chi tiết cho từng `service_code` / `code` (khi xóa tự gỡ `service_config_id` trên `jobs` về `NULL`) |
| `GET/POST/PATCH/DELETE` | `/api/v1/webhooks` | Quản lý callback URL và secret cho webhook (chỉ trả `has_secret`) |

---

## 5. Quy ước Webhook gửi về Backend (Bước 4)

- **Sự kiện hỗ trợ:** `job.completed`, `job.failed`
- **Header xác thực:** `X-Webhook-Signature: sha256=<hex_digest>` được tạo bằng HMAC-SHA256 từ `secret` và raw request body (`app/core/security.py::sign_webhook_payload`).
- **Trạng thái giao hàng (`jobs.webhook_status`):** `pending` \| `delivered` \| `failed` \| `null` (nếu job chạy đồng bộ qua `/run` hoặc chưa có webhook active).
