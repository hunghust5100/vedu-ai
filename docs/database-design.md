# Thiết Kế CSDL — `ai-service` (6 Bảng, Mở Rộng Đa Dịch Vụ AI)

> [!NOTE]
> Thiết kế **6 bảng cốt lõi** trên PostgreSQL (gồm 5 bảng service-agnostic + `outbox_events`), hoàn toàn **độc lập nghiệp vụ (service-agnostic)** để dùng chung cho **OCR**, **Solve** (giải đề / giải bài tập), và bất kỳ dịch vụ AI nào thêm về sau (`grading`, `question_gen`, `explain`, `chat`...) mà **không cần thêm hay sửa bảng**.

---

## 1. Sơ đồ quan hệ logic (5 bảng — Không dùng Foreign Key ở DB)

> [!IMPORTANT]
> Hệ thống **không dùng ràng buộc khóa ngoại (`FOREIGN KEY`)** ở tầng PostgreSQL. Các cột tham chiếu (`service_configs.provider_id`, `jobs.service_config_id`, `job_logs.job_id`) là cột `UUID` bình thường có **Index**, toàn bộ việc kiểm tra tồn tại và đối chiếu dữ liệu được thực hiện chủ động trong code ở tầng Service.

```mermaid
erDiagram
    providers ||--o{ service_configs : "logical ref (provider_id)"
    service_configs ||--o{ jobs : "logical ref (service_config_id)"
    jobs ||--o{ job_logs : "logical ref (job_id)"

    providers {
        uuid id PK
        varchar code UK
        varchar provider_type
        varchar base_url
        text encrypted_api_key
        timestamptz created_at
        timestamptz updated_at
    }

    service_configs {
        uuid id PK
        varchar service_code
        varchar code
        varchar pipeline_type
        uuid provider_id
        varchar model
        varchar default_thinking
        boolean is_default
        jsonb config
        timestamptz created_at
        timestamptz updated_at
    }

    webhooks {
        uuid id PK
        varchar service_code
        varchar url
        text encrypted_secret
        jsonb events
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }

    jobs {
        uuid id PK
        varchar external_id
        varchar service_code
        uuid service_config_id
        varchar model
        varchar status
        jsonb input
        jsonb output
        int input_tokens
        int output_tokens
        numeric credits
        numeric cost_usd
        varchar webhook_status
        timestamptz created_at
    }

    job_logs {
        bigserial id PK
        uuid job_id
        varchar step
        varchar status
        int attempt
        int tokens_in
        int tokens_out
        numeric cost_usd
        jsonb detail
        timestamptz created_at
    }
```

---

## 2. Chi tiết 5 bảng

### Bảng 1: `providers` — Kết nối nhà cung cấp AI & API Key (dùng chung mọi service)
Một lần khai báo provider & API key có thể dùng đồng thời cho cả `ocr`, `solve`, `grading`...

| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `UUID` | PK | |
| `code` | `VARCHAR(64)` | UNIQUE, NOT NULL | VD: `gemini`, `openai`, `openrouter`, `vllm_local`, `llamacloud` |
| `name` | `VARCHAR(100)` | NOT NULL | Tên hiển thị trên Web UI |
| `provider_type` | `VARCHAR(32)` | NOT NULL | `gemini` \| `openai_compatible` \| `llamacloud` *(dễ thêm `anthropic`, `custom` sau)* |
| `base_url` | `VARCHAR(512)` | NULL | Endpoint tùy chỉnh (cho `openai_compatible` hoặc proxy) |
| `encrypted_api_key` | `TEXT` | NOT NULL | API Key mã hóa trong DB (Fernet / AES-256-GCM) |
| `key_hint` | `VARCHAR(24)` | NOT NULL | Chuỗi mask hiển thị trên UI, VD: `AIza...9f3K` |
| `extra_config` | `JSONB` | DEFAULT `{}` | Custom headers, timeout, organization... |
| `is_active` | `BOOLEAN` | DEFAULT `true` | |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | |

---

### Bảng 2: `service_configs` — Cấu hình Model, Thinking & Pipeline cho từng dịch vụ AI
Mỗi dịch vụ (`ocr`, `solve`, `grading`...) có thể có **1 hoặc nhiều cấu hình** (VD: `ocr/llm`, `ocr/llama_extract`, `solve/fast`, `solve/deep`), trong đó 1 cấu hình được đánh dấu `is_default = true`.

| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `UUID` | PK | |
| `service_code` | `VARCHAR(64)` | NOT NULL | Tên dịch vụ: `ocr`, `solve`, `grading`, `question_gen`... |
| `code` | `VARCHAR(64)` | NOT NULL | Mã preset trong dịch vụ: `default`, `llm`, `llama_extract`, `llama_parse`, `deep`... |
| `name` | `VARCHAR(120)` | NOT NULL | Tên hiển thị trên Web UI |
| `pipeline_type` | `VARCHAR(32)` | NOT NULL | Loại luồng xử lý của service đó (VD `ocr`: `llm` \| `llama_parse` \| `llama_extract`; `solve`: `llm` \| `multi_step`) |
| `provider_id` | `UUID` | NOT NULL, INDEX | Tham chiếu logic tới `providers.id` (không FK — tự đối chiếu trong code service) |
| `model` | `VARCHAR(128)` | NOT NULL | Tên model thực (`gemini-3.5-flash-lite`, `gpt-4.1-mini`...) hoặc tier (`cost_effective`, `agentic`) |
| `default_thinking` | `VARCHAR(32)` | NULL | Mức thinking mặc định: `minimal` / `low` / `medium` / `high` / `"0"` / `"1024"` / `null` |
| `is_default` | `BOOLEAN` | DEFAULT `false` | Cấu hình mặc định khi Backend chỉ gọi theo `service_code` |
| `config` | `JSONB` | DEFAULT `{}` | Tham số đặc thù từng dịch vụ + đơn giá + prompt/schema (xem mẫu bên dưới) |
| `is_active` | `BOOLEAN` | DEFAULT `true` | |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | |

*Constraints & Indexes:*
- `UNIQUE (service_code, code)`
- `UNIQUE (service_code) WHERE is_default = true` (mỗi dịch vụ chỉ có tối đa 1 cấu hình mặc định)

**Cách cột `config` (JSONB) thích ứng với từng dịch vụ:**
```json
// Dịch vụ "ocr" — code: "llm" (Gemini hoặc OpenAI-compatible)
{
  "dpi": 150,
  "max_pages_per_call": 15,
  "temperature": null,
  "structured_output": true,
  "prompt": "ocr/image-to-exam.v5.md",
  "retries": 3,
  "pricing": { "input_per_m": 0.30, "output_per_m": 2.50, "cached_per_m": 0.03 }
}

// Dịch vụ "ocr" — code: "llama_extract"
{
  "dpi": 150,
  "parse_tier": "cost_effective",
  "extract_tier": "cost_effective",
  "cite_sources": true,
  "prompt": "ocr/extract-system.v2.md",
  "schema": "ocr/exam.extract.v2.schema.json",
  "pricing": { "usd_per_credit": 0.0015, "credits_per_page": 5, "parse_credits_per_page": 3 }
}

// Dịch vụ "ocr" — code: "llama_parse" (LlamaParse + LLM)
{
  "dpi": 150,
  "parse_provider_id": "<uuid-llamacloud>",
  "parse_tier": "agentic",
  "prompt": "ocr/markdown-to-exam.v2.md",
  "pricing": { "input_per_m": 0.30, "output_per_m": 2.50, "usd_per_credit": 0.0015, "parse_credits_per_page": 10 }
}

// Dịch vụ "solve" (mở rộng sau) — code: "default" hoặc "deep"
{
  "temperature": 0.2,
  "structured_output": true,
  "prompt": "solve/solve-question.v1.md",
  "system_prompt_override": null,
  "max_output_tokens": 8192,
  "pricing": { "input_per_m": 0.30, "output_per_m": 2.50 }
}
```

---

### Bảng 3: `webhooks` — Cấu hình Webhook gửi kết quả về Backend
Hỗ trợ 1 webhook chung cho cả hệ thống hoặc cấu hình URL riêng theo từng dịch vụ (`ocr`, `solve`...).

| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `UUID` | PK | |
| `service_code` | `VARCHAR(64)` | NULL | `NULL` = áp dụng cho mọi dịch vụ, hoặc gắn riêng `ocr` / `solve` |
| `url` | `VARCHAR(1024)` | NOT NULL | Callback URL phía Backend |
| `encrypted_secret` | `TEXT` | NULL | Secret mã hóa ký HMAC (`X-Webhook-Signature`) |
| `events` | `JSONB` | DEFAULT `["job.completed","job.failed"]` | Sự kiện gửi đi |
| `is_active` | `BOOLEAN` | DEFAULT `true` | |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | |

---

### Bảng 4: `jobs` — Lịch sử chạy, Token & Chi phí cho mọi dịch vụ AI
Dùng chung cho cả job chạy **bất đồng bộ** (Redis + Webhook, VD: `ocr`, `solve` cả đề) lẫn **đồng bộ** (HTTP trả thẳng, VD: `solve` nhanh 1 câu nếu cần sau này).

| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `UUID` | PK | Job ID |
| `external_id` | `VARCHAR(128)` | NULL, INDEX | ID tham chiếu phía Backend (VD `exam_123`, `question_456`) |
| `service_code` | `VARCHAR(64)` | NOT NULL | `ocr`, `solve`, `grading`... |
| `service_config_id` | `UUID` | NULL, INDEX | Tham chiếu logic tới `service_configs.id` (không FK) |
| `pipeline_type` | `VARCHAR(32)` | NOT NULL | `llm`, `llama_parse`, `llama_extract`, `multi_step`... |
| `model` | `VARCHAR(128)` | NULL | Tên model/tier thực tế đã chạy |
| `status` | `VARCHAR(24)` | NOT NULL | `queued` \| `running` \| `succeeded` \| `failed` |
| `input` | `JSONB` | NOT NULL | Đầu vào tùy dịch vụ — VD `ocr`: `{file_url, pages}`; `solve`: `{question, images, subject}` |
| `config_snapshot` | `JSONB` | NOT NULL | Ảnh chụp cấu hình lúc chạy (provider, base_url, model, thinking, config — **không có API key**) |
| `output` | `JSONB` | NULL | Kết quả tùy dịch vụ — VD `ocr`: `{exam, artifacts: {storage: "s3", bucket, images: [{filename, object_key, bucket, content_type, size_bytes, sha256}]}, schema_errors}`; `solve`: `{answer, steps, explanation}` |
| `input_tokens` | `INT` | DEFAULT `0` | Tổng token đầu vào (từ API metadata) |
| `output_tokens` | `INT` | DEFAULT `0` | Tổng token đầu ra (từ API metadata) |
| `cached_tokens` | `INT` | DEFAULT `0` | Token đọc từ cache |
| `credits` | `NUMERIC(10,2)` | DEFAULT `0` | Credits tiêu thụ (nếu dùng LlamaParse / LlamaExtract) |
| `cost_usd` | `NUMERIC(12,6)` | DEFAULT `0` | Tổng chi phí USD tính tự động từ usage metadata × đơn giá |
| `usage_meta` | `JSONB` | DEFAULT `{}` | Raw usage metadata từ API + chỉ số riêng dịch vụ (`thinking_tokens`, `pages`, `figures_cropped`...) |
| `duration_ms` | `INT` | NULL | Tổng thời gian xử lý (ms) |
| `error` | `TEXT` | NULL | Chi tiết lỗi nếu thất bại |
| `webhook_status` | `VARCHAR(24)` | NULL | `pending` \| `delivered` \| `failed` \| `null` (nếu chạy sync không dùng webhook) |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | |
| `started_at` | `TIMESTAMPTZ` | NULL | Thời điểm worker claim job sang `running` (dùng cho stale job recovery) |
| `finished_at` | `TIMESTAMPTZ` | NULL | |

*Indexes:* `(service_code, created_at DESC)`, `(status, created_at DESC)`, `(external_id)`.

---

### Bảng 5: `job_logs` — Log chi tiết từng bước gọi AI & gửi Webhook

| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `BIGSERIAL` | PK | |
| `job_id` | `UUID` | NOT NULL, INDEX | Tham chiếu logic tới `jobs.id` (không FK) |
| `step` | `VARCHAR(48)` | NOT NULL | Tên bước: `llm_call`, `llama_parse`, `llama_extract`, `solve_step`, `verify_step`, `webhook`, `error` |
| `status` | `VARCHAR(24)` | NOT NULL | `ok` \| `failed` \| `retrying` |
| `attempt` | `INT` | DEFAULT `1` | Lần thử thứ mấy |
| `duration_ms` | `INT` | NULL | Thời gian bước này (ms) |
| `tokens_in` | `INT` | DEFAULT `0` | |
| `tokens_out` | `INT` | DEFAULT `0` | |
| `credits` | `NUMERIC(10,2)` | DEFAULT `0` | |
| `cost_usd` | `NUMERIC(12,6)` | DEFAULT `0` | |
| `detail` | `JSONB` | DEFAULT `{}` | Chi tiết gọn: `{chunk, finish_reason}` hoặc `{url, http_status, response}` hoặc `{error}` |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | |

---

### Bảng 6: `outbox_events` — Transactional Outbox (At-least-once sang Redis / S3)

| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `UUID` | PK | |
| `aggregate_type` | `VARCHAR(64)` | NOT NULL | VD: `job` |
| `aggregate_id` | `UUID` | NOT NULL | Tham chiếu logic tới `jobs.id` (không FK) |
| `event_type` | `VARCHAR(64)` | NOT NULL | `job.enqueue` \| `webhook.enqueue` \| `storage.delete_prefix` |
| `payload` | `JSONB` | NOT NULL | Dữ liệu thực thi sự kiện |
| `status` | `VARCHAR(24)` | NOT NULL | `pending` \| `processing` \| `processed` \| `failed` |
| `retry_count` | `INT` | DEFAULT `0` | Số lần đã retry |
| `max_retries` | `INT` | DEFAULT `5` | Ngưỡng retry tối đa trước khi đánh dấu `failed` |
| `next_retry_at` | `TIMESTAMPTZ` | NOT NULL | Thời điểm tới hạn retry tiếp theo |
| `locked_at` | `TIMESTAMPTZ` | NULL | Thời điểm worker claim bằng `FOR UPDATE SKIP LOCKED` |
| `processed_at` | `TIMESTAMPTZ` | NULL | Thời điểm hoàn tất |
| `last_error` | `TEXT` | NULL | Lỗi gần nhất (tối đa 2000 ký tự) |
| `created_at` | `TIMESTAMPTZ` | NOT NULL | |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL | |

*Indexes:* `ix_outbox_events_poll (status, next_retry_at)`, `ix_outbox_events_aggregate (aggregate_type, aggregate_id)`, `ix_outbox_events_processed_at (status, processed_at)`, `ix_outbox_events_locked_at (status, locked_at)`.

---

## 3. Khả năng mở rộng dịch vụ mới (Plug-in Pattern trong FastAPI)

Với 5 bảng trên, cấu trúc code `ai-service/` tách theo **Service Registry**:
- **Redis Queue tách theo `service_code`**: `ai:queue:ocr`, `ai:queue:solve`... giúp job `solve` nhẹ không bị nghẽn sau job `ocr` nặng hàng chục trang.
- **API thống nhất cho Backend**:
  - `POST /api/v1/services/{service_code}/jobs` — Gửi job cho bất kỳ service nào (`ocr`, `solve`...), tùy chọn truyền `config_code` và `overrides` (VD override `thinking` riêng cho 1 request).
  - `GET /api/v1/services/{service_code}/configs` — Xem các cấu hình của service.
  - `PATCH /api/v1/services/{service_code}/model` — **Set nhanh model, provider, `default_thinking` cho service** (`ocr`, `solve`...) từ Backend hoặc Web UI.
  - `GET /api/v1/jobs/{job_id}` — Xem kết quả, token, chi phí & log từng bước.
- **Thêm dịch vụ mới (VD `solve`) sau này chỉ cần 3 bước, không đụng DB:**
  1. Thêm thư mục handler `app/services/solve/` (implement interface `BaseAIService`).
  2. Đăng ký vào registry bằng `@register_service` (`SERVICE_REGISTRY["solve"] = SolveService`).
  3. Tạo cấu hình `service_configs` với `service_code = "solve"` trên Web UI (chọn luôn provider Gemini/OpenAI đã lưu sẵn) → chạy ngay!
