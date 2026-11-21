"""seed sample providers, service_configs and webhook

Revision ID: 0002_seed_sample_data
Revises: 0001_init_core_tables
Create Date: 2026-11-21 22:06:00

"""
from __future__ import annotations

import json
import uuid
from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_seed_sample_data"
down_revision: Union[str, Sequence[str], None] = "0001_init_core_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# UUID cố định giúp migration seed idempotent và downgrade xóa sạch đúng bản ghi mẫu.
GEMINI_PROVIDER_ID = uuid.UUID("11111111-1111-4111-8111-111111111101")
LLAMACLOUD_PROVIDER_ID = uuid.UUID("11111111-1111-4111-8111-111111111102")
OPENAI_PROVIDER_ID = uuid.UUID("11111111-1111-4111-8111-111111111103")

OCR_LLM_CONFIG_ID = uuid.UUID("22222222-2222-4222-8222-222222222201")
OCR_LLAMA_EXTRACT_CONFIG_ID = uuid.UUID("22222222-2222-4222-8222-222222222202")
OCR_LLAMA_PARSE_CONFIG_ID = uuid.UUID("22222222-2222-4222-8222-222222222203")

DEFAULT_WEBHOOK_ID = uuid.UUID("33333333-3333-4333-8333-333333333301")

providers_table = sa.table(
    "providers",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("code", sa.String),
    sa.column("name", sa.String),
    sa.column("provider_type", sa.String),
    sa.column("base_url", sa.String),
    sa.column("encrypted_api_key", sa.Text),
    sa.column("key_hint", sa.String),
    sa.column("extra_config", postgresql.JSONB),
    sa.column("is_active", sa.Boolean),
)

service_configs_table = sa.table(
    "service_configs",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("service_code", sa.String),
    sa.column("code", sa.String),
    sa.column("name", sa.String),
    sa.column("pipeline_type", sa.String),
    sa.column("provider_id", postgresql.UUID(as_uuid=True)),
    sa.column("model", sa.String),
    sa.column("default_thinking", sa.String),
    sa.column("is_default", sa.Boolean),
    sa.column("config", postgresql.JSONB),
    sa.column("is_active", sa.Boolean),
)

webhooks_table = sa.table(
    "webhooks",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("service_code", sa.String),
    sa.column("url", sa.String),
    sa.column("encrypted_secret", sa.Text),
    sa.column("events", postgresql.JSONB),
    sa.column("is_active", sa.Boolean),
)


def _jsonb_literal(value: Any) -> sa.Cast[Any]:
    return sa.cast(sa.literal(json.dumps(value, ensure_ascii=False)), postgresql.JSONB)


def upgrade() -> None:
    provider_rows = [
        {
            "id": GEMINI_PROVIDER_ID,
            "code": "gemini",
            "name": "Google Gemini",
            "provider_type": "gemini",
            "base_url": None,
            "encrypted_api_key": "",
            "key_hint": "not-set",
            "extra_config": _jsonb_literal({}),
            "is_active": False,
        },
        {
            "id": LLAMACLOUD_PROVIDER_ID,
            "code": "llamacloud",
            "name": "LlamaCloud",
            "provider_type": "llamacloud",
            "base_url": "https://api.cloud.llamaindex.ai",
            "encrypted_api_key": "",
            "key_hint": "not-set",
            "extra_config": _jsonb_literal({}),
            "is_active": False,
        },
        {
            "id": OPENAI_PROVIDER_ID,
            "code": "openai",
            "name": "OpenAI Compatible",
            "provider_type": "openai_compatible",
            "base_url": "https://api.openai.com/v1",
            "encrypted_api_key": "",
            "key_hint": "not-set",
            "extra_config": _jsonb_literal({}),
            "is_active": False,
        },
    ]
    for row in provider_rows:
        op.execute(
            postgresql.insert(providers_table)
            .values(**row)
            .on_conflict_do_nothing()
        )

    service_config_rows = [
        {
            "id": OCR_LLM_CONFIG_ID,
            "service_code": "ocr",
            "code": "llm",
            "name": "OCR - Gemini LLM (Direct Image)",
            "pipeline_type": "llm",
            "provider_id": GEMINI_PROVIDER_ID,
            "model": "gemini-2.5-flash",
            "default_thinking": "low",
            "is_default": True,
            "config": _jsonb_literal(
                {
                    "dpi": 150,
                    "max_pages_per_call": 15,
                    "temperature": None,
                    "structured_output": True,
                    "prompt": "ocr/image-to-exam.v5.md",
                    "retries": 3,
                    "pricing": {
                        "input_per_m": 0.30,
                        "output_per_m": 2.50,
                        "cached_per_m": 0.03,
                    },
                }
            ),
            "is_active": True,
        },
        {
            "id": OCR_LLAMA_EXTRACT_CONFIG_ID,
            "service_code": "ocr",
            "code": "llama_extract",
            "name": "OCR - LlamaExtract",
            "pipeline_type": "llama_extract",
            "provider_id": LLAMACLOUD_PROVIDER_ID,
            "model": "cost_effective",
            "default_thinking": None,
            "is_default": False,
            "config": _jsonb_literal(
                {
                    "dpi": 150,
                    "parse_tier": "cost_effective",
                    "extract_tier": "cost_effective",
                    "cite_sources": True,
                    "prompt": "ocr/extract-system.v2.md",
                    "schema": "ocr/exam.extract.v2.schema.json",
                    "pricing": {
                        "usd_per_credit": 0.0015,
                        "credits_per_page": 5,
                        "parse_credits_per_page": 3,
                    },
                }
            ),
            "is_active": True,
        },
        {
            "id": OCR_LLAMA_PARSE_CONFIG_ID,
            "service_code": "ocr",
            "code": "llama_parse",
            "name": "OCR - LlamaParse + LLM",
            "pipeline_type": "llama_parse",
            "provider_id": GEMINI_PROVIDER_ID,
            "model": "gemini-2.5-flash",
            "default_thinking": "low",
            "is_default": False,
            "config": _jsonb_literal(
                {
                    "dpi": 150,
                    "parse_provider_id": str(LLAMACLOUD_PROVIDER_ID),
                    "parse_tier": "agentic",
                    "prompt": "ocr/markdown-to-exam.v2.md",
                    "pricing": {
                        "input_per_m": 0.30,
                        "output_per_m": 2.50,
                        "usd_per_credit": 0.0015,
                        "parse_credits_per_page": 10,
                    },
                }
            ),
            "is_active": True,
        },
    ]
    for row in service_config_rows:
        op.execute(
            postgresql.insert(service_configs_table)
            .values(**row)
            .on_conflict_do_nothing()
        )

    op.execute(
        postgresql.insert(webhooks_table)
        .values(
            id=DEFAULT_WEBHOOK_ID,
            service_code=None,
            url="http://localhost:8000/api/webhooks/ai-service",
            encrypted_secret=None,
            events=_jsonb_literal(["job.completed", "job.failed"]),
            is_active=False,
        )
        .on_conflict_do_nothing()
    )


def downgrade() -> None:
    op.execute(
        webhooks_table.delete().where(webhooks_table.c.id == DEFAULT_WEBHOOK_ID)
    )
    op.execute(
        service_configs_table.delete().where(
            service_configs_table.c.id.in_(
                [
                    OCR_LLM_CONFIG_ID,
                    OCR_LLAMA_EXTRACT_CONFIG_ID,
                    OCR_LLAMA_PARSE_CONFIG_ID,
                ]
            )
        )
    )
    op.execute(
        providers_table.delete().where(
            providers_table.c.id.in_(
                [
                    GEMINI_PROVIDER_ID,
                    LLAMACLOUD_PROVIDER_ID,
                    OPENAI_PROVIDER_ID,
                ]
            )
        )
    )
