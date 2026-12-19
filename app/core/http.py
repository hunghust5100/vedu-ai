"""Quản lý singleton httpx.AsyncClient dùng chung cho API và Worker."""

from __future__ import annotations

import httpx

_http_client: httpx.AsyncClient | None = None


def get_http_client() -> httpx.AsyncClient:
    """Lấy singleton httpx.AsyncClient với connection pool dùng lại."""
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
            follow_redirects=False,
        )
    return _http_client


async def close_http_client() -> None:
    """Đóng singleton httpx.AsyncClient khi ứng dụng hoặc worker dừng."""
    global _http_client
    if _http_client is not None:
        if not _http_client.is_closed:
            await _http_client.aclose()
        _http_client = None
