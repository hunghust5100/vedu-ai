# AI Service (FastAPI)

Dịch vụ AI mở rộng đa tác vụ (OCR, Solve, ...) sử dụng FastAPI, PostgreSQL, Redis và Webhook.

## Cài đặt & Chạy nhanh

Trong thư mục `ai-service/`:

```bash
# 1. Tạo & kích hoạt virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Cài đặt dependencies
pip install -r requirements.txt

# 3. Tạo file môi trường
cp .env.example .env

# 4. Khởi động PostgreSQL + Redis (dev local)
docker compose up -d postgres redis

# 5. Chạy FastAPI (dev reload)
uvicorn app.main:app --reload --port 8001
```

Hoặc chạy toàn bộ bằng Docker (PostgreSQL + Redis + FastAPI):

```bash
docker compose up -d --build
```

## Kiểm tra

- Health check: `GET http://127.0.0.1:8001/health`
- Swagger UI: `http://127.0.0.1:8001/docs`
- Unit tests:

```bash
.venv/bin/pytest -q tests
```

## Tài liệu

Xem chi tiết kiến trúc, thiết kế CSDL, đặc tả API và lộ trình phát triển trong thư mục [`docs/`](./docs/README.md):

- [Kiến trúc hệ thống](./docs/architecture.md)
- [Thiết kế CSDL (5 bảng)](./docs/database-design.md)
- [Đặc tả API dự kiến](./docs/api-spec.md)
- [Lộ trình triển khai](./docs/roadmap.md)
