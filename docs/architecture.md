# Kiến Trúc Hệ Thống — `ai-service`

## 1. Tổng quan công nghệ

| Thành phần | Công nghệ | Vai trò |
|---|---|---|
| API Framework | FastAPI + Uvicorn | REST API bất đồng bộ & OpenAPI/Swagger (`/docs`) |
| Cơ sở dữ liệu | PostgreSQL 16 + SQLAlchemy 2.0 (async) + `psycopg` + Alembic | Lưu cấu hình provider, service config, webhook, lịch sử job, log & bảng `outbox_events` (không lưu file/blob ảnh) |
| Hàng đợi & Cache | Redis 7 (`redis.asyncio`) | Tách hàng đợi theo `service_code` (`ai:queue:{service_code}`), webhook retry ZSET & cache LlamaCloud có TTL |
| Object Storage | S3 / MinIO (`boto3` qua `asyncio.to_thread`) | Lưu trực tiếp ảnh hình vẽ đã cắt tại `{S3_OCR_IMAGES_PREFIX}/{job_id}/{filename}` |
| HTTP Client | Singleton `httpx.AsyncClient` (`app/core/http.py`) | Tái sử dụng connection pool cho tải PDF, gọi LLM REST API và gửi Webhook |
| Bảo mật | `cryptography` (Fernet) + HMAC-SHA256 | Mã hóa API Key / Webhook Secret trong DB; ký xác thực payload webhook |
| Giao diện quản trị | Jinja2 + Static assets (`app/web/`) | Web UI quản lý provider, cấu hình model/thinking và theo dõi job |
| Triển khai | Docker (`python:3.13-slim`, non-root, `read_only: true`) + Docker Compose | Chạy đồng bộ `postgres`, `redis`, `migrate` (one-shot), `api`, `worker` |

---

## 2. Cấu trúc thư mục

```text
ai-service/
├── app/
│   ├── main.py              # Khởi tạo FastAPI, CORS động, lifespan (S3, HTTP, Redis, DB)
│   ├── core/
│   │   ├── config.py        # Pydantic Settings đọc biến môi trường từ .env
│   │   ├── database.py      # Async SQLAlchemy engine, Base, AsyncSessionLocal, get_db()
│   │   ├── http.py          # Singleton httpx.AsyncClient connection pool
│   │   ├── redis.py         # Async Redis client & quy ước tên queue
│   │   ├── security.py      # encrypt_secret/decrypt_secret (Fernet), mask_key, sign_webhook_payload
│   │   └── storage.py       # S3StorageClient (put/get/delete_prefix/check_ready)
│   ├── models/              # 6 ORM models (providers, service_configs, webhooks, jobs, job_logs, outbox_events)
│   ├── repositories/        # Tầng truy vấn async (No-FK logical integrity)
│   ├── schemas/             # Pydantic schemas cho request/response
│   ├── api/
│   │   ├── deps.py          # Xác thực ADMIN_API_KEY & DI factories
│   │   ├── router.py        # Gom router /health, /ready và /api/v1/*
│   │   └── v1/              # health, providers, service_configs, webhooks, jobs
│   ├── providers/           # Adapter gọi AI provider (Gemini, OpenAI-compatible, LlamaCloud)
│   ├── services/
│   │   ├── __init__.py      # BaseAIService + SERVICE_REGISTRY (@register_service)
│   │   ├── helpers.py       # Helper dùng chung (normalize/require/merge config)
│   │   └── ocr/             # Nghiệp vụ OCR in-memory + upload S3 (llm, llama_extract, llama_parse)
│   ├── workers/             # Worker Redis queue, OutboxRelay (SKIP LOCKED), stale job recovery & Webhook dispatcher
│   └── web/                 # Admin Web UI (templates/ và static/)
├── alembic/                 # Migrations bất đồng bộ (0001 -> 0003)
├── assets/
│   ├── prompts/ocr/         # File prompt mẫu theo phiên bản
│   └── schemas/ocr/         # JSON schema định nghĩa đầu ra
└── docs/                    # Tài liệu kiến trúc, CSDL, API và lộ trình
```

---

## 3. Luồng xử lý Zero Local Disk (Async Job + S3 + Webhook)

```mermaid
sequenceDiagram
    participant BE as Backend
    participant S3 as S3 / MinIO
    participant API as FastAPI (ai-service)
    participant DB as PostgreSQL
    participant RQ as Redis Queue
    participant WK as Worker
    participant AI as AI Provider

    BE->>API: POST /api/v1/services/ocr/jobs {file_url (Presigned S3)}
    API->>DB: 1 TX: tạo jobs (queued) + outbox_events (job.enqueue)
    API-->>BE: 202 Accepted {job_id, status: queued}

    WK->>DB: OutboxRelay claim FOR UPDATE SKIP LOCKED
    WK->>RQ: RPUSH job_id vào ai:queue:ocr
    WK->>DB: Đánh dấu outbox processed

    WK->>RQ: BLPOP job_id từ ai:queue:ocr
    WK->>DB: Atomic claim (status=running, started_at=now)
    WK->>S3: Tải PDF bytes về RAM qua Presigned URL
    WK->>WK: Render trang PNG trong RAM (PyMuPDF)
    WK->>AI: Gọi Vision/Text LLM hoặc LlamaCloud
    AI-->>WK: JSON đề thi + usage metadata + bbox hình vẽ
    WK->>WK: Cắt hình vẽ PNG trong RAM (Pillow)
    WK->>S3: PUT ocr-images/{job_id}/{filename}
    WK->>DB: 1 TX: lưu output (artifacts.images), tokens, cost_usd, job_logs + outbox_events (webhook.enqueue)
    WK->>RQ: OutboxRelay đẩy webhook task vào ai:queue:webhook
    WK->>BE: POST Webhook (X-Webhook-Signature: sha256=...)
    Note over BE,S3: Backend có thể đăng ký trực tiếp object_key từ artifacts.images<br/>hoặc tải tạm qua GET /api/v1/jobs/{job_id}/images/{filename}
```

---

## 4. Nguyên tắc thiết kế cốt lõi

1. **Zero Local Disk (Stateless 100%):** Không ghi bất kỳ PDF, ảnh trang, raw debug hay cache nào ra ổ cứng local. Cả `api` và `worker` chạy với `read_only: true` + `tmpfs: [/tmp]`, scale multi-replica không cần shared volume.
2. **S3 Single-Upload (Phương án 2):** Ảnh cắt được upload trực tiếp 1 lần lên `{S3_OCR_IMAGES_PREFIX}/{job_id}/{filename}` (mặc định `ocr-images/...`) và trả kèm metadata (`filename`, `object_key`, `bucket`, `content_type`, `size_bytes`, `sha256`) trong `output.artifacts.images`.
3. **Multi-AI-Service (Plug-in Pattern):** Mọi dịch vụ AI kế thừa `BaseAIService` và đăng ký qua `@register_service`. Thêm service mới không cần sửa schema DB.
4. **Cô lập hàng đợi theo tác vụ:** Mỗi `service_code` có hàng đợi Redis riêng (`ai:queue:{service_code}`), pop xoay vòng round-robin.
5. **Khôi phục job kẹt chính xác:** `jobs.started_at` được ghi khi worker claim job; `_stale_job_recovery_loop()` chạy định kỳ để thu hồi các job kẹt quá `WORKER_STALE_JOB_TIMEOUT_SECONDS`.
6. **Bảo mật khóa bí mật:** API Key & Webhook Secret mã hóa **Fernet**; `config_snapshot` tuyệt đối không lưu API Key; webhook ký **HMAC-SHA256**.
7. **Transactional Outbox (At-least-once):** Mọi side effect sau DB (`job.enqueue`, `webhook.enqueue`, `storage.delete_prefix`) đều ghi vào `outbox_events` trong cùng transaction nghiệp vụ; `OutboxRelay` dùng `FOR UPDATE SKIP LOCKED`, exponential backoff, thu hồi stale lock và dọn event cũ theo retention.
