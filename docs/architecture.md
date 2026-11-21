# Kiến Trúc Hệ Thống — `ai-service`

## 1. Tổng quan công nghệ

| Thành phần | Công nghệ | Vai trò |
|---|---|---|
| API Framework | FastAPI + Uvicorn | REST API bất đồng bộ & OpenAPI/Swagger (`/docs`) |
| Cơ sở dữ liệu | PostgreSQL 16 + SQLAlchemy 2.0 (async) + `psycopg` + Alembic | Lưu cấu hình provider, service config, webhook, lịch sử job & log |
| Hàng đợi & Cache | Redis 7 (`redis.asyncio`) | Tách hàng đợi xử lý bất đồng bộ theo `service_code` (`ai:queue:{service_code}`) |
| Bảo mật | `cryptography` (Fernet) + HMAC-SHA256 | Mã hóa API Key / Webhook Secret trong DB; ký xác thực payload webhook |
| Giao diện quản trị | Jinja2 + Static assets (`app/web/`) | Web UI quản lý provider, cấu hình model/thinking và theo dõi job |
| Triển khai | Docker (`python:3.13-slim`, non-root) + Docker Compose | Chạy đồng bộ `postgres`, `redis`, `api` |

---

## 2. Cấu trúc thư mục

```text
ai-service/
├── app/
│   ├── main.py              # Khởi tạo FastAPI, CORS, lifespan (storage, DB, Redis)
│   ├── core/
│   │   ├── config.py        # Pydantic Settings đọc biến môi trường từ .env
│   │   ├── database.py      # Async SQLAlchemy engine, Base, AsyncSessionLocal, get_db()
│   │   ├── redis.py         # Async Redis client & queue_name_for(service_code)
│   │   └── security.py      # encrypt_secret/decrypt_secret (Fernet), mask_key, sign_webhook_payload
│   ├── models/              # 5 ORM models (providers, service_configs, webhooks, jobs, job_logs)
│   ├── schemas/             # Pydantic schemas cho request/response
│   ├── api/
│   │   ├── router.py        # Gom router gốc
│   │   └── v1/
│   │       └── health.py    # GET /health
│   ├── providers/           # Adapter gọi AI provider (Gemini, OpenAI-compatible, LlamaCloud...)
│   ├── services/
│   │   ├── __init__.py      # BaseAIService + SERVICE_REGISTRY (@register_service)
│   │   └── ocr/             # Nghiệp vụ OCR (llm, llama_extract, llama_parse)
│   ├── workers/             # Worker tiêu thụ Redis queue & Webhook dispatcher
│   └── web/                 # Admin Web UI (templates/ và static/)
├── assets/
│   ├── prompts/ocr/         # File prompt mẫu theo phiên bản
│   └── schemas/ocr/         # JSON schema định nghĩa đầu ra
├── docs/                    # Tài liệu kiến trúc, CSDL, API và lộ trình
├── storage/                 # Tệp tạm, ảnh cắt, raw output (volume persistent)
└── tests/                   # Unit & integration tests (pytest)
```

---

## 3. Luồng xử lý bất đồng bộ (Async Job + Webhook)

```mermaid
sequenceDiagram
    participant BE as Backend
    participant API as FastAPI (ai-service)
    participant DB as PostgreSQL
    participant RQ as Redis Queue
    participant WK as Worker
    participant AI as AI Provider

    BE->>API: POST /api/v1/services/{service_code}/jobs
    API->>DB: Tạo bản ghi jobs (status=queued, config_snapshot)
    API->>RQ: Push job_id vào ai:queue:{service_code}
    API-->>BE: 202 Accepted {job_id, status: queued}

    WK->>RQ: Lấy job_id từ ai:queue:{service_code}
    WK->>DB: Cập nhật status=running
    WK->>AI: Gọi pipeline qua Service Registry & Provider Adapter
    AI-->>WK: Kết quả + usage metadata (tokens / credits)
    WK->>DB: Lưu output, tokens, cost_usd, job_logs (status=succeeded/failed)
    WK->>BE: POST Webhook (header X-Webhook-Signature: sha256=...)
    WK->>DB: Cập nhật webhook_status + log webhook
```

---

## 4. Nguyên tắc thiết kế cốt lõi

1. **Multi-AI-Service (Plug-in Pattern):** Mọi dịch vụ AI kế thừa `BaseAIService` trong `app/services/__init__.py` và đăng ký qua `@register_service`. Thêm service mới không cần sửa schema DB.
2. **Cô lập hàng đợi theo tác vụ:** Mỗi `service_code` có hàng đợi Redis riêng (`ai:queue:{service_code}`) để tránh tác vụ nặng (như OCR nhiều trang) làm nghẽn tác vụ nhẹ (như giải nhanh 1 câu hỏi).
3. **Bảo mật khóa bí mật:**
   - API Key của provider và Webhook Secret được mã hóa bằng **Fernet** (`ENCRYPTION_MASTER_KEY` trong `.env`) trước khi lưu DB.
   - `config_snapshot` trong bảng `jobs` **tuyệt đối không lưu API key**.
   - Giao diện chỉ hiển thị `key_hint` đã che (`mask_key`, VD `AIza...9f3K`).
   - Payload webhook được ký HMAC-SHA256 (`sign_webhook_payload`) gửi kèm header `X-Webhook-Signature`.
