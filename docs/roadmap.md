# Lộ Trình Triển Khai — `ai-service`

## Tổng quan các bước

| Bước | Nội dung chính | Trạng thái |
|---|---|---|
| **Bước 1** | Khởi tạo cấu trúc FastAPI, `.venv`, Docker Compose (PostgreSQL 16 + Redis 7 + API), `core/`, `SERVICE_REGISTRY`, `/health`, `pytest` | Hoàn thành |
| **Bước 2** | Dựng 5 bảng ORM (`providers`, `service_configs`, `webhooks`, `jobs`, `job_logs`, không FK) + Alembic migration + seed dữ liệu mẫu + tích hợp mã hóa API key | Hoàn thành |
| **Bước 3** | API quản trị cấu hình (Providers, Service Configs, `PATCH /services/{service_code}/model`, Webhooks, Jobs/Logs) + Admin Web UI (Jinja2) | Tiếp theo |
| **Bước 4** | Redis Queue + Worker chạy bất đồng bộ + Webhook Dispatcher (ký HMAC-SHA256 + retry) | Chờ triển khai |
| **Bước 5** | Triển khai OCR Service (Providers: Gemini, OpenAI-compatible, LlamaCloud + các pipeline `llm` / `llama_extract` / `llama_parse` + tính token/chi phí tự động) | Chờ triển khai |

---

## Chi tiết các hạng mục còn lại

### Bước 2: ORM & Migration (PostgreSQL)
- Định nghĩa 5 SQLAlchemy async models trong `app/models/` theo đúng [database-design.md](./database-design.md):
  - `Provider` (`providers`)
  - `ServiceConfig` (`service_configs`) kèm unique partial index `UNIQUE (service_code) WHERE is_default = true`
  - `Webhook` (`webhooks`)
  - `Job` (`jobs`) kèm các index theo `(service_code, created_at DESC)`, `(status, created_at DESC)`, `(external_id)`
  - `JobLog` (`job_logs`)
- Khởi tạo Alembic (`alembic init`) hỗ trợ async engine và tạo migration đầu tiên.
- Viết test kiểm tra CRUD cơ bản, constraint và mã hóa/giải mã Fernet.

### Bước 3: API Quản trị & Web UI
- Xây dựng Pydantic schemas trong `app/schemas/`.
- Bảo vệ các endpoint quản trị bằng `ADMIN_API_KEY`.
- Tạo CRUD API cho `providers`, `service_configs`, `webhooks`, endpoint xem `jobs`/`job_logs`, và endpoint set nhanh model `PATCH /api/v1/services/{service_code}/model`.
- Xây dựng giao diện Web UI cấu hình trong `app/web/` (Jinja2 + static).

### Bước 4: Redis Worker & Webhook Dispatcher
- Tạo endpoint gửi job `POST /api/v1/services/{service_code}/jobs` đẩy `job_id` vào `ai:queue:{service_code}`.
- Viết worker trong `app/workers/` lắng nghe hàng đợi, thực thi service tương ứng qua `get_service_class(service_code)`, ghi nhận `job_logs`, token và chi phí.
- Viết Webhook Dispatcher có cơ chế retry + ký `X-Webhook-Signature` bằng `sign_webhook_payload()`.

### Bước 5: Triển khai OCR Service
- Bổ sung thư viện chuyên biệt OCR (`pymupdf`, `pillow`, `llama-cloud`, `jsonschema`...) vào `requirements.txt`.
- Copy/chuẩn hóa prompt và JSON schema vào `assets/prompts/ocr/` và `assets/schemas/ocr/`.
- Cài đặt các provider adapter trong `app/providers/` (`gemini`, `openai_compatible`, `llamacloud`).
- Cài đặt `OCRService` trong `app/services/ocr/` hỗ trợ 3 pipeline (`llm`, `llama_extract`, `llama_parse`) và đăng ký vào `SERVICE_REGISTRY`.
