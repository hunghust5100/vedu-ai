# Đặc Tả API Dự Kiến — `ai-service`

> [!NOTE]
> Tài liệu này tổng hợp các endpoint đã có và các endpoint quy ước sẽ triển khai ở Bước 3–4. Tài liệu tương tác Swagger UI luôn khả dụng tại `/docs`.

---

## 1. Hệ thống (Đã triển khai)

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/health` | Kiểm tra trạng thái sống của service (`status`, `service`, `env`, `version`) |
| `GET` | `/docs` | Swagger UI (OpenAPI) |

---

## 2. Dịch vụ AI & Jobs (Thống nhất theo `service_code`)

| Method | Path | Mô tả |
|---|---|---|
| `POST` | `/api/v1/services/{service_code}/jobs` | Tạo job cho dịch vụ (`ocr`, `solve`...), hỗ trợ tùy chọn `config_code` và `overrides` (VD override `thinking`) |
| `GET` | `/api/v1/services/{service_code}/configs` | Lấy danh sách cấu hình (`service_configs`) của dịch vụ |
| `PATCH` | `/api/v1/services/{service_code}/model` | Cập nhật nhanh `provider_id`, `model`, `default_thinking` cho cấu hình mặc định của dịch vụ |
| `GET` | `/api/v1/jobs/{job_id}` | Xem trạng thái, kết quả (`output`), usage (`tokens`, `credits`, `cost_usd`) và `job_logs` |
| `GET` | `/api/v1/jobs` | Danh sách lịch sử job (lọc theo `service_code`, `status`, `external_id`) |

---

## 3. Quản trị cấu hình (Bảo vệ bởi `ADMIN_API_KEY`)

| Method | Path | Mô tả |
|---|---|---|
| `GET/POST/PATCH/DELETE` | `/api/v1/providers` | Quản lý nhà cung cấp AI & API Key (API Key được mã hóa Fernet, chỉ trả về `key_hint`) |
| `GET/POST/PATCH/DELETE` | `/api/v1/service-configs` | Quản lý cấu hình chi tiết cho từng `service_code` / `code` |
| `GET/POST/PATCH/DELETE` | `/api/v1/webhooks` | Quản lý callback URL và secret cho webhook |

---

## 4. Quy ước Webhook gửi về Backend

- **Sự kiện hỗ trợ:** `job.completed`, `job.failed`
- **Header xác thực:** `X-Webhook-Signature: sha256=<hex_digest>` được tạo bằng HMAC-SHA256 từ `secret` và raw request body (`app/core/security.py::sign_webhook_payload`).
- **Trạng thái giao hàng (`jobs.webhook_status`):** `pending` \| `delivered` \| `failed` \| `null` (nếu job chạy đồng bộ).
