"""Adapter bất đồng bộ bọc SDK `llama-cloud` cho LlamaParse v2 và LlamaExtract v2."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any

from app.core.config import settings
from app.providers.base import (
    ExtractResult,
    ParseResult,
    calculate_credit_cost_usd,
    quantize_credits,
)

PARSE_EXPAND = ["markdown", "items", "usage"]

DEFAULT_PARSE_CREDITS_PER_PAGE: dict[str, int] = {
    "fast": 1,
    "cost_effective": 3,
    "agentic": 10,
    "agentic_plus": 25,
}
DEFAULT_EXTRACT_CREDITS_PER_PAGE: dict[str, int] = {
    "cost_effective": 5,
    "agentic": 15,
    "turbo": 35,
    "agentic_plus": 50,
}


def _default_client_factory(
    *,
    api_key: str,
    base_url: str | None = None,
    timeout: float | None = None,
    max_retries: int = 3,
) -> Any:
    from llama_cloud import LlamaCloud

    kwargs: dict[str, Any] = {"api_key": api_key, "max_retries": max_retries}
    if base_url:
        kwargs["base_url"] = base_url
    if timeout is not None:
        kwargs["timeout"] = timeout
    return LlamaCloud(**kwargs)


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class LlamaParseClient:
    """Wrapper bất đồng bộ cho LlamaParse v2."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        pricing: dict[str, Any] | None = None,
        cache_dir: Path | None = None,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/") if base_url else None
        self.pricing = dict(pricing or {})
        self.cache_dir = cache_dir or (settings.storage_dir / "cache" / "parse")
        self._client_factory = client_factory or _default_client_factory

    def _estimate_credits(self, result: dict[str, Any], tier: str) -> Decimal:
        raw_credits = ((result.get("job") or {}).get("usage") or {}).get("credits")
        if raw_credits is not None:
            return quantize_credits(Decimal(str(raw_credits)))

        pages = len((result.get("items") or {}).get("pages") or [])
        per_page = self.pricing.get("parse_credits_per_page")
        if isinstance(per_page, dict):
            rate = Decimal(str(per_page.get(tier, DEFAULT_PARSE_CREDITS_PER_PAGE.get(tier, 10))))
        elif per_page is not None:
            rate = Decimal(str(per_page))
        else:
            rate = Decimal(str(DEFAULT_PARSE_CREDITS_PER_PAGE.get(tier, 10)))
        return quantize_credits(Decimal(pages) * rate)

    async def parse(
        self,
        pdf_path: Path,
        *,
        tier: str = "agentic",
        version: str = "latest",
        options: dict[str, Any] | None = None,
        timeout_s: float = 1800.0,
        retries: int = 5,
        use_cache: bool = False,
    ) -> ParseResult:
        cfg: dict[str, Any] = {"tier": tier, "version": version, **(options or {})}
        pdf_bytes = await asyncio.to_thread(Path(pdf_path).read_bytes)
        cache_key = hashlib.sha1(
            pdf_bytes + json.dumps(cfg, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        cache_file = self.cache_dir / f"{cache_key}.json"

        t0 = time.perf_counter()
        if use_cache and cache_file.is_file():
            result = json.loads(await asyncio.to_thread(cache_file.read_text, encoding="utf-8"))
            cached = True
        else:
            result = await asyncio.to_thread(
                self._call_sync,
                Path(pdf_path).name,
                pdf_bytes,
                cfg,
                timeout_s,
                retries,
            )
            cached = False
            if use_cache:
                await asyncio.to_thread(_write_json_atomic, cache_file, result)

        credits = self._estimate_credits(result, tier)
        cost_usd = calculate_credit_cost_usd(credits, self.pricing)
        duration_ms = int((time.perf_counter() - t0) * 1000)
        return ParseResult(
            result=result,
            credits=credits,
            cost_usd=cost_usd,
            cached=cached,
            cache_key=cache_key,
            duration_ms=duration_ms,
        )

    def _call_sync(
        self,
        filename: str,
        pdf_bytes: bytes,
        cfg: dict[str, Any],
        timeout_s: float,
        retries: int,
    ) -> dict[str, Any]:
        client = self._client_factory(
            api_key=self.api_key,
            base_url=self.base_url,
            max_retries=retries,
        )
        res = client.parsing.parse(
            upload_file=(filename, pdf_bytes, "application/pdf"),
            expand=PARSE_EXPAND,
            timeout=timeout_s,
            **cfg,
        )
        out = res.model_dump(mode="json") if hasattr(res, "model_dump") else dict(res)
        status = (out.get("job") or {}).get("status")
        if status != "COMPLETED":
            raise RuntimeError(
                f"LlamaParse job {(out.get('job') or {}).get('id')} {status}: "
                f"{(out.get('job') or {}).get('error_message')}"
            )
        return out


class LlamaExtractClient:
    """Wrapper bất đồng bộ cho LlamaExtract v2 (upload, create, async poll)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        pricing: dict[str, Any] | None = None,
        cache_dir: Path | None = None,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/") if base_url else None
        self.pricing = dict(pricing or {})
        self.cache_dir = cache_dir or (settings.storage_dir / "cache" / "llamaextract")
        self._client_factory = client_factory or _default_client_factory

    def _compute_credits(
        self,
        raw_job: dict[str, Any],
        *,
        pages: int,
        tier: str,
        parse_tier: str,
    ) -> Decimal:
        usage = raw_job.get("usage") or {}
        raw_credits = usage.get("credits")

        raw_parse_rate = self.pricing.get("parse_credits_per_page")
        if isinstance(raw_parse_rate, dict):
            parse_cr = Decimal(
                str(raw_parse_rate.get(parse_tier, DEFAULT_PARSE_CREDITS_PER_PAGE.get(parse_tier, 0)))
            )
        elif raw_parse_rate is not None:
            parse_cr = Decimal(str(raw_parse_rate))
        else:
            parse_cr = Decimal(str(DEFAULT_PARSE_CREDITS_PER_PAGE.get(parse_tier, 0)))

        raw_extract_rate = self.pricing.get("credits_per_page")
        if isinstance(raw_extract_rate, dict):
            extract_cr = Decimal(
                str(raw_extract_rate.get(tier, DEFAULT_EXTRACT_CREDITS_PER_PAGE.get(tier, 5)))
            )
        elif raw_extract_rate is not None:
            extract_cr = Decimal(str(raw_extract_rate))
        else:
            extract_cr = Decimal(str(DEFAULT_EXTRACT_CREDITS_PER_PAGE.get(tier, 5)))

        if raw_credits is None:
            credits = Decimal(pages) * (extract_cr + parse_cr)
        elif (
            usage.get("parse_credits") is None
            and parse_cr > 0
            and raw_credits == usage.get("extract_credits")
        ):
            credits = Decimal(str(raw_credits)) + Decimal(pages) * parse_cr
        else:
            credits = Decimal(str(raw_credits))

        return quantize_credits(credits)

    async def extract(
        self,
        pdf_path: Path,
        *,
        data_schema: dict[str, Any],
        system_prompt: str,
        tier: str = "cost_effective",
        parse_tier: str = "cost_effective",
        extraction_target: str = "per_doc",
        cite_sources: bool = True,
        confidence_scores: bool = True,
        version: str | None = None,
        advanced_citations: bool | None = None,
        timeout_s: float = 600.0,
        sdk_retries: int = 3,
        upload_retries: int = 3,
        poll_interval_s: float = 5.0,
        poll_timeout_s: float = 1800.0,
        use_cache: bool = False,
        n_pages: int = 0,
    ) -> ExtractResult:
        pdf_bytes = await asyncio.to_thread(Path(pdf_path).read_bytes)
        pdf_name = Path(pdf_path).name

        conf: dict[str, Any] = {
            "data_schema": data_schema,
            "parse_tier": parse_tier,
            "tier": tier,
            "extraction_target": extraction_target,
            "system_prompt": system_prompt,
            "cite_sources": cite_sources,
            "confidence_scores": confidence_scores,
        }
        if version:
            conf["version"] = version
        if advanced_citations is not None:
            conf["advanced_citations"] = bool(advanced_citations)

        cache_hash = hashlib.sha1(
            pdf_bytes + json.dumps(conf, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        cache_file = self.cache_dir / f"{tier}-{parse_tier}-{cache_hash}.json"

        t0 = time.perf_counter()
        if use_cache and cache_file.is_file():
            raw_job = json.loads(await asyncio.to_thread(cache_file.read_text, encoding="utf-8"))
            cached = True
        else:
            client = self._client_factory(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=timeout_s,
                max_retries=sdk_retries,
            )

            file_obj = None
            last_err: Exception | None = None
            for attempt in range(max(1, upload_retries)):
                try:
                    file_obj = await asyncio.to_thread(
                        client.files.create,
                        file=(pdf_name, pdf_bytes, "application/pdf"),
                        purpose="extract",
                    )
                    break
                except Exception as exc:
                    last_err = exc
                    if attempt + 1 < upload_retries:
                        await asyncio.sleep(2**attempt)
            if file_obj is None:
                raise RuntimeError(
                    f"LlamaExtract upload '{pdf_name}' thất bại sau {upload_retries} lần: {last_err}"
                ) from last_err

            job = await asyncio.to_thread(
                client.extract.create,
                file_input=file_obj.id,
                configuration=conf,
            )

            while job.status not in ("COMPLETED", "FAILED", "CANCELLED"):
                if time.perf_counter() - t0 > poll_timeout_s:
                    raise TimeoutError(
                        f"LlamaExtract job {job.id} quá thời gian chờ ({poll_timeout_s}s)"
                    )
                await asyncio.sleep(poll_interval_s)
                job = await asyncio.to_thread(client.extract.get, job.id)

            if job.status != "COMPLETED":
                raise RuntimeError(
                    f"LlamaExtract job {job.id} {job.status}: {getattr(job, 'error_message', '')}"
                )

            expanded = await asyncio.to_thread(
                client.extract.get,
                job.id,
                expand=["extract_metadata", "usage"],
            )
            raw_job = (
                expanded.model_dump(mode="json")
                if hasattr(expanded, "model_dump")
                else dict(expanded)
            )
            raw_job["_fileId"] = file_obj.id
            cached = False
            if use_cache:
                await asyncio.to_thread(_write_json_atomic, cache_file, raw_job)

        extract_result = raw_job.get("extract_result")
        if not isinstance(extract_result, dict):
            raise ValueError("LlamaExtract không trả về object `extract_result`")

        credits = self._compute_credits(
            raw_job,
            pages=n_pages,
            tier=tier,
            parse_tier=parse_tier,
        )
        cost_usd = calculate_credit_cost_usd(credits, self.pricing)
        duration_ms = int((time.perf_counter() - t0) * 1000)

        return ExtractResult(
            raw_job=raw_job,
            extract_result=extract_result,
            extract_metadata=raw_job.get("extract_metadata"),
            credits=credits,
            cost_usd=cost_usd,
            cached=cached,
            duration_ms=duration_ms,
        )
