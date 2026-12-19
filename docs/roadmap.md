# Lộ Trình Triển Khai — `ai-service`

## Tổng quan các bước

| Bước | Nội dung chính | Trạng thái |
|---|---|---|
| **Bước 1** | Khởi tạo cấu trúc FastAPI, Docker Compose (PostgreSQL 16 + Redis 7 + API + Worker + Migrate), `core/`, `SERVICE_REGISTRY`, `/health`, `/ready` | Hoàn thành |
| **Bước 2** | Dựng 5 bảng ORM (`providers`, `service_configs`, `webhooks`, `jobs` kèm `started_at`, `job_logs`, không FK) + Alembic migrations (`0001`–`0003`) + seed dữ liệu mẫu + mã hóa Fernet | Hoàn thành |
| **Bước 3** | API quản trị cấu hình (Providers, Service Configs, `PATCH /services/{service_code}/model`, Webhooks, Jobs/Logs) + Admin Web UI (Jinja2) | Hoàn thành |
| **Bước 4** | Redis Queue + Worker chạy bất đồng bộ (recovery định kỳ theo `started_at`) + Webhook Dispatcher (ký HMAC-SHA256 + Retry ZSET) | Hoàn thành |
| **Bước 5** | OCR Service (Providers: Gemini, OpenAI-compatible, LlamaCloud + 3 pipeline `llm` / `llama_extract` / `llama_parse` + tính token/chi phí tự động) | Hoàn thành |
| **Bước 6** | Refactor **Zero Local Disk (S3 Phương án 2)**: xử lý PDF/ảnh 100% trong RAM, upload ảnh cắt thẳng lên S3 (`ocr-images/{job_id}/{filename}`), cache LlamaCloud qua Redis, shared `httpx.AsyncClient`, sửa `split_pages`, gộp helper trùng lặp, sẵn sàng deploy `read_only: true` | Hoàn thành |
| **Bước 7** | Triển khai **Transactional Outbox Pattern** (`outbox_events`, migration `0004`, `FOR UPDATE SKIP LOCKED`, `OutboxRelay` cho `job.enqueue`, `webhook.enqueue`, `storage.delete_prefix`, maintenance loop & API `/api/v1/outbox`) | Hoàn thành |

---

## Hướng mở rộng tiếp theo

- Thêm dịch vụ AI mới (VD: `solve`, `grading`, `question_gen`) bằng cách tạo handler kế thừa `BaseAIService` trong `app/services/<service_code>/` và đăng ký qua `@register_service`.
- Tận dụng `output.artifacts.images` (`bucket`, `object_key`, `size_bytes`, `sha256`, `content_type`) phía `backend-service` để đăng ký trực tiếp thành `StoredFile` trên S3 mà không cần tải ngược qua `GET /api/v1/jobs/{job_id}/images/{filename}`.
