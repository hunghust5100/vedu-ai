# AI Service

Microservice AI mở rộng đa tác vụ (hiện triển khai **OCR đề thi**; dễ mở rộng thêm `solve`, `grading`, `question_gen`, ...) xây dựng bằng **FastAPI**, **PostgreSQL 16**, **Redis 7**, **S3/MinIO** và **Webhook**.

### Điểm nổi bật

- **Zero Local Disk (Stateless 100%):** Không ghi PDF, ảnh trang, raw debug hay cache xuống ổ cứng local. Cả `api` và `worker` chạy non-root với `read_only: true` + `tmpfs: [/tmp]`, sẵn sàng scale multi-replica.
- **S3 Single-Upload:** Toàn bộ xử lý PDF/ảnh chạy trong RAM (`PyMuPDF` + `Pillow`); ảnh cắt được upload thẳng lên S3/MinIO theo prefix `ocr-images/{job_id}/{filename}` kèm metadata (`object_key`, `bucket`, `content_type`, `size_bytes`, `sha256`).
- **Transactional Outbox Pattern:** Mọi side effect (`job.enqueue`, `webhook.enqueue`, `storage.delete_prefix`) được ghi vào `outbox_events` trong cùng 1 transaction PostgreSQL với dữ liệu nghiệp vụ; `OutboxRelay` dùng `FOR UPDATE SKIP LOCKED`, exponential backoff, thu hồi lock kẹt và tự dọn theo retention.
- **Plug-in Multi-AI-Service:** Dịch vụ mới kế thừa `BaseAIService` và đăng ký qua `@register_service` — không cần sửa schema CSDL.
- **Bảo mật:** API Key & Webhook Secret mã hóa **Fernet** trong DB (`config_snapshot` không lưu key), `/api/v1/*` bảo vệ bằng `ADMIN_API_KEY`, webhook ký **HMAC-SHA256**.

---

## Công nghệ sử dụng

| Thành phần | Công nghệ |
|---|---|
| API Framework | FastAPI + Uvicorn (async, OpenAPI `/docs`) |
| CSDL | PostgreSQL 16 + SQLAlchemy 2.0 (async) + `psycopg` + Alembic (`0001` → `0002`, 6 bảng No-FK, không seed data) |
| Hàng đợi & Cache | Redis 7 (`ai:queue:{service_code}`, `ai:queue:webhook`, ZSET retry, cache LlamaCloud TTL) |
| Object Storage | S3 / MinIO (`boto3` qua `asyncio.to_thread`) |
| Xử lý tài liệu & ảnh | PyMuPDF + Pillow (100% trong RAM) |
| AI Providers | Google Gemini REST API, OpenAI-compatible (`/chat/completions`), LlamaCloud SDK v2 |
| HTTP Pool | Singleton `httpx.AsyncClient` (`app/core/http.py`) |
| Admin UI | Jinja2 + Vanilla JS (`/`) |
| Đóng gói | Docker (`python:3.13-slim`, non-root, `read_only: true`) + Docker Compose |

---

## Kiến trúc & Luồng xử lý

Hệ thống Docker Compose gồm 5 service: `postgres`, `redis`, `migrate` (one-shot `alembic upgrade head`), `api` (`:8001`), và `worker`.

```text
Client / Backend
   │  POST /api/v1/services/ocr/jobs {input: {file_url | file_base64}}
   ▼
[api] ── 1 TX ──▶ PostgreSQL (jobs: queued + outbox_events: job.enqueue)
                        │
                        ▼ (FOR UPDATE SKIP LOCKED)
[worker: OutboxRelay] ──▶ Redis (ai:queue:ocr)
                        │
                        ▼ (BLPOP round-robin)
[worker: JobExecutor] ──▶ OCRService (RAM: PyMuPDF → AI Provider → Pillow)
                        │   └─ PUT ảnh cắt ──▶ S3/MinIO (ocr-images/{job_id}/{filename})
                        │
                        └── 1 TX ──▶ PostgreSQL (jobs + job_logs + outbox_events: webhook.enqueue)
                                           │
                                           ▼
[worker: OutboxRelay] ──▶ Redis (ai:queue:webhook)
                        │
                        ▼ (retry backoff qua ZSET)
[worker: WebhookDispatcher] ──▶ Backend (POST + X-Webhook-Signature: sha256=...)
```

---

## Cấu trúc thư mục

```text
ai-service/
├── app/
│   ├── main.py              # FastAPI app, CORS động, lifespan (S3, HTTP, Redis, DB)
│   ├── core/                # config, database, http, redis, security, storage (S3)
│   ├── models/              # 6 ORM models (providers, service_configs, webhooks, jobs, job_logs, outbox_events)
│   ├── repositories/        # Tầng truy vấn async (No-FK integrity, SKIP LOCKED)
│   ├── schemas/             # Pydantic schemas request/response
│   ├── api/                 # deps, router, v1 (health, providers, service_configs, webhooks, jobs, outbox)
│   ├── providers/           # Gemini, OpenAI-compatible, LlamaCloud (parse/extract)
│   ├── services/            # SERVICE_REGISTRY, helpers, CRUD services & ocr/
│   ├── workers/             # queue, outbox (OutboxRelay), executor, webhook, runner
│   └── web/                 # Admin Web UI (Jinja2 templates + static)
├── alembic/                 # Async migrations production (0001_init_core_tables → 0002_add_outbox_events, không seed data)
├── assets/                  # Prompt & JSON Schema chuẩn hóa cho OCR (llm.md, llama-parse.md, llama-extract.md)
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## OCR Pipelines hỗ trợ

Đầu vào hợp lệ cho `ocr` (`POST /api/v1/services/ocr/jobs` hoặc `/run`): **`file_url`** (`http`/`https`, streaming giới hạn `OCR_MAX_FILE_BYTES`) hoặc **`file_base64`**.

| `pipeline_type` | Mô tả |
|---|---|
| `llm` | Render PDF sang PNG bytes trong RAM → gọi Vision LLM (Gemini / OpenAI-compatible), tự chia chunk đều theo `max_pages_per_call` → hậu xử lý LaTeX/JSON & cắt ảnh theo `box_2d` upload S3 |
| `llama_parse` *(alias `parse_llm`)* | Gọi LlamaParse v2 lấy Markdown + bbox hình → Text LLM chuyển sang JSON chuẩn → kiểm tra dừng sớm & cắt ảnh upload S3 |
| `llama_extract` | Gọi LlamaExtract v2 theo schema riêng → hậu xử lý + lazy render cắt ảnh theo citation bbox upload S3 |

Ảnh cắt được trả về trong `output.artifacts`:

```json
{
  "storage": "s3",
  "bucket": "exam-files",
  "images": [
    {
      "filename": "p01_f1.png",
      "object_key": "ocr-images/<job_id>/p01_f1.png",
      "bucket": "exam-files",
      "content_type": "image/png",
      "size_bytes": 42310,
      "sha256": "<hex>"
    }
  ]
}
```

---

## Cài đặt & Chạy Local (Dev)

Trong thư mục `ai-service/`:

```bash
# 1. Tạo & kích hoạt virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Cài đặt dependencies
pip install -r requirements.txt

# 3. Tạo file môi trường
cp .env.example .env

# Sinh ENCRYPTION_MASTER_KEY (Fernet)
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# 4. Khởi động PostgreSQL, Redis và chạy migration
docker compose up -d postgres redis migrate

# 5. Chạy API (cổng 8001) & Worker (mỗi lệnh 1 terminal)
uvicorn app.main:app --reload --port 8001
python -m app.workers.runner
```

---

## Deploy Production (Docker Compose)

Container `migrate` tự chạy `alembic upgrade head` trước khi `api` và `worker` khởi động. Cả `api` và `worker` chạy non-root, `read_only: true` + `tmpfs: [/tmp]`.

```bash
cp .env.example .env
# Cập nhật các giá trị bắt buộc bên dưới rồi khởi chạy:
docker compose up -d --build
```

**Checklist trước khi deploy:**
- `APP_ENV=production` và `DEBUG=false` (tránh bật SQLAlchemy SQL echo).
- `ENCRYPTION_MASTER_KEY` hợp lệ (Fernet 32-byte urlsafe base64).
- `ADMIN_API_KEY` mạnh và đồng bộ với Backend.
- `CORS_ORIGINS` cấu hình danh sách domain cụ thể nếu gọi từ trình duyệt.
- Bộ biến `S3_*` (`S3_ENDPOINT`, `S3_REGION`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_PATH_STYLE_ACCESS`, `S3_OCR_IMAGES_PREFIX`).

> Lưu ý: nếu `S3_ENDPOINT` để trống mà không có AWS IAM Role/credentials, endpoint `/ready` sẽ trả `503` với `"s3": "error"`.

---

## Biến môi trường chính

| Nhóm | Biến tiêu biểu | Ghi chú |
|---|---|---|
| Ứng dụng | `APP_ENV`, `DEBUG`, `HOST`, `PORT`, `CORS_ORIGINS` | Mặc định `DEBUG=false`, cổng `8001` |
| Hạ tầng | `DATABASE_URL`, `REDIS_URL` | PostgreSQL async (`postgresql+psycopg://...`) & Redis |
| Bảo mật | `ENCRYPTION_MASTER_KEY`, `ADMIN_API_KEY` | Bắt buộc cấu hình trước khi chạy |
| OCR & Cache | `OCR_MAX_FILE_BYTES`, `LLAMACLOUD_CACHE_TTL_SECONDS` | Mặc định `100MB` & TTL `86400s` trên Redis |
| S3 / MinIO | `S3_ENDPOINT`, `S3_REGION`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_PATH_STYLE_ACCESS`, `S3_AUTO_CREATE_BUCKET`, `S3_OCR_IMAGES_PREFIX` | Mặc định prefix ảnh `ocr-images` |
| Worker & Webhook | `WORKER_SERVICES`, `WORKER_CONCURRENCY`, `WORKER_POLL_TIMEOUT_SECONDS`, `WORKER_STALE_JOB_TIMEOUT_SECONDS`, `WORKER_STALE_RECOVERY_INTERVAL_SECONDS`, `WEBHOOK_CONCURRENCY`, `WEBHOOK_TIMEOUT_SECONDS`, `WEBHOOK_MAX_RETRIES`, `WEBHOOK_RETRY_BASE_DELAY_SECONDS`, `WEBHOOK_RETRY_POLL_INTERVAL_SECONDS` | Để trống `WORKER_SERVICES` để tự nghe theo `SERVICE_REGISTRY` |
| Outbox Relay | `OUTBOX_ENABLED`, `OUTBOX_POLL_INTERVAL_SECONDS`, `OUTBOX_BATCH_SIZE`, `OUTBOX_MAX_RETRIES`, `OUTBOX_RETRY_BASE_DELAY_SECONDS`, `OUTBOX_RETRY_MAX_DELAY_SECONDS`, `OUTBOX_STALE_LOCK_TIMEOUT_SECONDS`, `OUTBOX_MAINTENANCE_INTERVAL_SECONDS`, `OUTBOX_PROCESSED_RETENTION_DAYS` | Tự thu hồi lock kẹt và dọn event cũ |

Xem đầy đủ giá trị mặc định trong [`.env.example`](./.env.example).

---

## API & Endpoint chính

Tất cả endpoint dưới `/api/v1/*` yêu cầu header `X-API-Key: <ADMIN_API_KEY>` hoặc `Authorization: Bearer <ADMIN_API_KEY>`.

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/health` | Liveness check (`status`, `service`, `env`, `version`) |
| `GET` | `/ready` | Readiness check (PostgreSQL + Redis + S3), trả `200` / `503` |
| `GET` | `/` | Admin Web UI (Jinja2) |
| `GET` | `/docs` | Swagger UI (OpenAPI) |
| `POST` | `/api/v1/services/{service_code}/jobs` | Tạo job bất đồng bộ (`202 Accepted`, 1 TX với `outbox_events`) |
| `POST` | `/api/v1/services/{service_code}/run` | Chạy đồng bộ trả kết quả ngay (`200 OK`) |
| `GET` | `/api/v1/services/{service_code}/configs` | Danh sách cấu hình của dịch vụ |
| `PATCH` | `/api/v1/services/{service_code}/model` | Đổi nhanh provider / model / thinking mặc định |
| `GET` / `DELETE` | `/api/v1/jobs`, `/api/v1/jobs/{job_id}` | Tra cứu lịch sử, xóa job (`?delete_storage_objects=true` để xếp lịch xóa S3) |
| `GET` | `/api/v1/jobs/{job_id}/logs` | Xem log chi tiết từng bước của job |
| `GET` | `/api/v1/jobs/{job_id}/images/{filename}` | Proxy đọc ảnh cắt trực tiếp từ S3 |
| `CRUD` | `/api/v1/providers` | Quản trị nhà cung cấp AI & API Key (Fernet) |
| `CRUD` | `/api/v1/service-configs` | Quản trị preset cấu hình theo `service_code` |
| `CRUD` | `/api/v1/webhooks` | Quản trị callback URL & secret (HMAC-SHA256) |
| `GET` | `/api/v1/outbox`, `/api/v1/outbox/{event_id}` | Tra cứu sự kiện `outbox_events` |
| `POST` | `/api/v1/outbox/{event_id}/retry` | Retry thủ công sự kiện `failed` / `pending` |

**Webhook callback** gửi về Backend kèm header `X-Webhook-Event` (`job.completed` | `job.failed`), `X-Job-Id`, `X-Webhook-Attempt`, và `X-Webhook-Signature: sha256=<hmac_hex>`.
