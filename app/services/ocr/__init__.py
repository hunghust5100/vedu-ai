"""Package dịch vụ OCR (import để tự đăng ký OCRService vào SERVICE_REGISTRY)."""

from app.services.ocr.service import OCRService, resolve_ocr_pipeline

__all__ = ["OCRService", "resolve_ocr_pipeline"]
