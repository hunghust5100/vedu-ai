from __future__ import annotations

from datetime import datetime
import json
import re

import httpx

from app.core.config import settings
from app.main import app


async def test_web_ui_renders_login_gate_clean_layout_and_metadata():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]

        html = resp.text
        current_year = datetime.now().year

        # Trang đăng nhập hiển thị đầu tiên, app-shell ẩn trước khi xác thực
        assert 'id="login-screen"' in html
        assert 'id="login-form"' in html
        assert 'class="app-shell hidden"' in html

        # Sidebar, Header, Footer đầy đủ + Copyright động theo năm hiện tại
        assert '<aside class="sidebar"' in html
        assert '<header class="topbar">' in html
        assert '<footer class="app-footer">' in html
        assert (
            f'Copyright by hungtunes @<span id="footer-year" class="js-current-year">{current_year}</span>'
            in html
        )

        # Không còn các icon và thành phần thừa đã gỡ bỏ
        assert "nav-icon" not in html
        assert "brand-logo" not in html
        assert "Swagger API Docs" not in html
        assert "Health Endpoint" not in html
        assert "footer-clock" not in html
        assert "health-chip" not in html
        assert "Override Model" not in html
        assert "Override Thinking" not in html

        # Không lộ khóa bí mật trong HTML
        if settings.admin_api_key:
            assert settings.admin_api_key not in html
        if settings.encryption_master_key:
            assert settings.encryption_master_key not in html

        # Metadata động từ backend (không hard code)
        match = re.search(
            r'<script id="ui-meta-data" type="application/json">(.*?)</script>',
            html,
            re.S,
        )
        assert match is not None
        ui_meta = json.loads(match.group(1))
        assert "ocr" in ui_meta["registered_services"]
        assert {"gemini", "openai_compatible", "llamacloud"}.issubset(
            set(ui_meta["provider_types"])
        )
        assert {"llm", "llama_extract", "llama_parse"}.issubset(set(ui_meta["pipeline_types"]))
        assert {"queued", "running", "succeeded", "failed"}.issubset(set(ui_meta["job_statuses"]))

        # /admin redirect về /
        redirect_resp = await client.get("/admin", follow_redirects=False)
        assert redirect_resp.status_code == 307
        assert redirect_resp.headers["location"] == "/"

        # Static assets sẵn sàng
        css_resp = await client.get("/static/styles.css")
        assert css_resp.status_code == 200
        assert "text/css" in css_resp.headers["content-type"]

        js_resp = await client.get("/static/app.js")
        assert js_resp.status_code == 200
        assert "javascript" in js_resp.headers["content-type"]
