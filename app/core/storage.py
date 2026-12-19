"""Client S3/MinIO bất đồng bộ (boto3 qua asyncio.to_thread) cho kiến trúc Zero Local Disk."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import settings

logger = logging.getLogger(__name__)

_NOT_FOUND_CODES = {"404", "NoSuchKey", "NoSuchBucket", "NotFound"}


@dataclass(slots=True)
class UploadedObject:
    """Metadata chuẩn của tệp nhị phân đã upload trực tiếp lên S3/MinIO."""

    filename: str
    object_key: str
    bucket: str
    content_type: str
    size_bytes: int
    sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "object_key": self.object_key,
            "bucket": self.bucket,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
        }


def _sanitize_filename(filename: str) -> str:
    safe_name = Path(filename).name.strip()
    if not safe_name or safe_name != filename or "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError(f"Tên tệp không hợp lệ: {filename!r}")
    return safe_name


def _error_code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code") or exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") or "")


class S3StorageClient:
    """Wrapper S3/MinIO không ghi ổ cứng local, dùng chung cho OCR Worker và API proxy."""

    def __init__(
        self,
        *,
        endpoint_url: str = "",
        region: str = "us-east-1",
        bucket: str = "exam-files",
        access_key: str = "",
        secret_key: str = "",
        path_style_access: bool = True,
        ocr_images_prefix: str = "ocr-images",
        client: BaseClient | None = None,
    ) -> None:
        self.endpoint_url = endpoint_url.strip().rstrip("/")
        self.region = region.strip() or "us-east-1"
        self.bucket = bucket.strip()
        self.access_key = access_key.strip()
        self.secret_key = secret_key.strip()
        self.path_style_access = path_style_access
        self.ocr_images_prefix = ocr_images_prefix.strip().strip("/") or "ocr-images"
        self._client: BaseClient | None = client

    def is_configured(self) -> bool:
        """Kiểm tra cấu hình S3 đủ để kết nối (IAM role hợp lệ khi dùng AWS S3 mặc định)."""
        if not self.bucket:
            return False
        if self.endpoint_url:
            return bool(self.access_key and self.secret_key)
        return True

    def _get_client(self) -> BaseClient:
        if not self.is_configured():
            raise RuntimeError(
                "S3 storage chưa được cấu hình đầy đủ (cần S3_BUCKET; nếu dùng S3_ENDPOINT cần thêm S3_ACCESS_KEY và S3_SECRET_KEY)"
            )
        if self._client is None:
            kwargs: dict[str, Any] = {
                "region_name": self.region,
                "config": Config(
                    s3={"addressing_style": "path" if self.path_style_access else "auto"},
                    retries={"max_attempts": 3, "mode": "standard"},
                ),
            }
            if self.endpoint_url:
                kwargs["endpoint_url"] = self.endpoint_url
            if self.access_key and self.secret_key:
                kwargs["aws_access_key_id"] = self.access_key
                kwargs["aws_secret_access_key"] = self.secret_key
            self._client = boto3.client("s3", **kwargs)
        return self._client

    def close(self) -> None:
        """Đóng client botocore nếu có."""
        if self._client is not None:
            close_fn = getattr(self._client, "close", None)
            if callable(close_fn):
                close_fn()
            self._client = None

    def build_job_image_prefix(self, job_id: str | UUID) -> str:
        return f"{self.ocr_images_prefix}/{job_id}/"

    def build_job_image_key(self, job_id: str | UUID, filename: str) -> str:
        safe_name = _sanitize_filename(filename)
        return f"{self.ocr_images_prefix}/{job_id}/{safe_name}"

    def _ensure_bucket_sync(self) -> None:
        client = self._get_client()
        try:
            client.head_bucket(Bucket=self.bucket)
            return
        except ClientError as exc:
            if _error_code(exc) not in _NOT_FOUND_CODES:
                raise

        create_kwargs: dict[str, Any] = {"Bucket": self.bucket}
        if not self.endpoint_url and self.region != "us-east-1":
            create_kwargs["CreateBucketConfiguration"] = {"LocationConstraint": self.region}
        client.create_bucket(**create_kwargs)
        logger.info("Đã tự động tạo bucket S3 '%s'", self.bucket)

    async def ensure_bucket(self) -> None:
        """Đảm bảo bucket S3 tồn tại (tạo mới nếu 404)."""
        await asyncio.to_thread(self._ensure_bucket_sync)

    def _check_ready_sync(self) -> bool:
        try:
            self._get_client().head_bucket(Bucket=self.bucket)
            return True
        except (ClientError, BotoCoreError, RuntimeError) as exc:
            logger.warning("Kiểm tra S3 readiness thất bại: %s", exc)
            return False

    async def check_ready(self) -> bool:
        """Kiểm tra kết nối tới S3 bucket bằng head_bucket."""
        return await asyncio.to_thread(self._check_ready_sync)

    def _put_bytes_sync(
        self,
        object_key: str,
        data: bytes,
        content_type: str,
        metadata: dict[str, str] | None,
    ) -> UploadedObject:
        client = self._get_client()
        digest = hashlib.sha256(data).hexdigest()
        kwargs: dict[str, Any] = {
            "Bucket": self.bucket,
            "Key": object_key,
            "Body": data,
            "ContentType": content_type,
        }
        if metadata:
            kwargs["Metadata"] = {str(k): str(v) for k, v in metadata.items()}
        client.put_object(**kwargs)
        return UploadedObject(
            filename=Path(object_key).name,
            object_key=object_key,
            bucket=self.bucket,
            content_type=content_type,
            size_bytes=len(data),
            sha256=digest,
        )

    async def put_bytes(
        self,
        object_key: str,
        data: bytes,
        *,
        content_type: str = "image/png",
        metadata: dict[str, str] | None = None,
    ) -> UploadedObject:
        """Upload bytes trực tiếp lên S3 và trả metadata kèm SHA-256."""
        return await asyncio.to_thread(self._put_bytes_sync, object_key, data, content_type, metadata)

    def _get_bytes_sync(self, object_key: str) -> tuple[bytes, str] | None:
        client = self._get_client()
        try:
            resp = client.get_object(Bucket=self.bucket, Key=object_key)
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND_CODES:
                return None
            raise
        body = resp["Body"]
        try:
            data = body.read()
        finally:
            body.close()
        content_type = str(resp.get("ContentType") or "application/octet-stream")
        return data, content_type

    async def get_bytes(self, object_key: str) -> tuple[bytes, str] | None:
        """Đọc bytes và Content-Type từ S3; trả None nếu object không tồn tại."""
        return await asyncio.to_thread(self._get_bytes_sync, object_key)

    def _delete_prefix_sync(self, prefix: str) -> int:
        client = self._get_client()
        paginator = client.get_paginator("list_objects_v2")
        deleted = 0
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            contents = page.get("Contents") or []
            if not contents:
                continue
            objects = [{"Key": item["Key"]} for item in contents if "Key" in item]
            for start in range(0, len(objects), 1000):
                batch = objects[start : start + 1000]
                client.delete_objects(
                    Bucket=self.bucket,
                    Delete={"Objects": batch, "Quiet": True},
                )
                deleted += len(batch)
        return deleted

    async def delete_prefix(self, prefix: str) -> int:
        """Xóa toàn bộ objects trên S3 dưới tiền tố prefix."""
        return await asyncio.to_thread(self._delete_prefix_sync, prefix)


_storage_client: S3StorageClient | None = None


def get_storage_client() -> S3StorageClient:
    """Lấy singleton S3StorageClient dựa trên cấu hình hiện tại."""
    global _storage_client
    if _storage_client is None:
        _storage_client = S3StorageClient(
            endpoint_url=settings.s3_endpoint,
            region=settings.s3_region,
            bucket=settings.s3_bucket,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
            path_style_access=settings.s3_path_style_access,
            ocr_images_prefix=settings.s3_ocr_images_prefix,
        )
    return _storage_client


def close_storage_client() -> None:
    """Đóng singleton S3StorageClient khi dừng ứng dụng hoặc worker."""
    global _storage_client
    if _storage_client is not None:
        _storage_client.close()
        _storage_client = None
