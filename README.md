# AI Service (FastAPI)

Dịch vụ AI mở rộng đa tác vụ (OCR, Solve, ...) sử dụng FastAPI, PostgreSQL, Redis, S3/MinIO và Webhook.

**Thiết kế Zero Local Disk:** không ghi bất kỳ tệp PDF, ảnh trang, raw debug hay cache nào xuống ổ cứng local. Toàn bộ PDF được tải/xử lý trong RAM, ảnh cắt được upload trực tiếp lên S3/MinIO theo tiền tố `ocr-images/{job_id}/{filename}`, và cache LlamaCloud lưu trên Redis có TTL.

## Cài đặt & Chạy Local (Dev)

Trong thư mục `ai-service/`:

```bash
# 1. Tạo & kích hoạt virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Cài đặt dependencies
pip install -r requirements.txt

# 3. Tạo file môi trường & cấu hình S3/MinIO + ENCRYPTION_MASTER_KEY + ADMIN_API_KEY
cp .env.example .env

# 4. Khởi động PostgreSQL + Redis + chạy migration
docker compose up -d postgres redis migrate

# 5. Chạy FastAPI API (cổng 8001) & Worker độc lập
uvicorn app.main:app --reload --port 8001
python -m app.workers.runner
```

## Deploy Production (Docker Compose)

Container `api` và `worker` chạy bằng non-root user với `read_only: true` + `tmpfs: [/tmp]`, tự động chạy `alembic upgrade head` qua service one-shot `migrate` trước khi khởi động:

```bash
cp .env.example .env
# Điền ENCRYPTION_MASTER_KEY, ADMIN_API_KEY, CORS_ORIGINS và thông tin S3/MinIO
docker compose up -d --build
```

## Kiểm tra

- Liveness check: `GET http://127.0.0.1:8001/health`
- Readiness check (PostgreSQL + Redis + S3): `GET http://127.0.0.1:8001/ready`
- Swagger UI: `http://127.0.0.1:8001/docs`
- Admin Web UI: `http://127.0.0.1:8001/`

## Tài liệu

- [Kiến trúc hệ thống](./docs/architecture.md)
- [Thiết kế CSDL (5 bảng)](./docs/database-design.md)
- [Đặc tả API](./docs/api-spec.md)
- [Lộ trình triển khai](./docs/roadmap.md)
