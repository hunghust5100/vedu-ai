# Tài Liệu Dự Án — `ai-service`

Thư mục này chứa toàn bộ tài liệu thiết kế, kiến trúc, quy ước API và lộ trình triển khai cho `ai-service`.

## Mục lục

| Tài liệu | Mô tả |
|---|---|
| [architecture.md](./architecture.md) | Kiến trúc tổng thể, cấu trúc thư mục, luồng xử lý job/webhook và cơ chế bảo mật |
| [database-design.md](./database-design.md) | Thiết kế CSDL PostgreSQL (5 bảng service-agnostic, ERD, cấu trúc JSONB, index) |
| [api-spec.md](./api-spec.md) | Đặc tả các HTTP endpoint (`/health`, `/api/v1/...`) và định dạng Webhook |
| [roadmap.md](./roadmap.md) | Lộ trình phát triển theo từng bước (Bước 1 → Bước 5) và trạng thái hiện tại |
