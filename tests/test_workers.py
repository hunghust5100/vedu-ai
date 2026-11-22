from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import uuid

from cryptography.fernet import Fernet
import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.redis import WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME, queue_name_for
from app.core.security import sign_webhook_payload
from app.models import (
    Job,
    JobLog,
    JobLogStatus,
    JobStatus,
    Provider,
    ProviderType,
    Webhook,
    WebhookStatus,
)
from app.repositories import JobLogRepository, JobRepository, ProviderRepository, WebhookRepository
from app.services import (
    SERVICE_REGISTRY,
    BaseAIService,
    ServiceExecutionResult,
    StepLogData,
    normalize_service_result,
)
from app.workers import (
    JobExecutor,
    JobQueueMessage,
    RedisQueueClient,
    WebhookDispatcher,
    WebhookTaskMessage,
    WorkerRunner,
)


async def _get_db_or_skip():
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL chưa sẵn sàng để chạy worker test: {exc}")

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory


async def _get_redis_or_skip() -> Redis:
    client = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        await client.ping()
    except Exception as exc:
        await client.aclose()
        pytest.skip(f"Redis chưa sẵn sàng để chạy queue test: {exc}")
    return client


def test_queue_message_serialization_and_normalization():
    job_id = uuid.uuid4()
    json_msg = JobQueueMessage(job_id=job_id, service_code="ocr").to_json()
    parsed = JobQueueMessage.from_raw("ai:queue:ocr", json_msg)
    assert parsed.job_id == job_id
    assert parsed.service_code == "ocr"

    plain_parsed = JobQueueMessage.from_raw("ai:queue:solve", str(job_id))
    assert plain_parsed.job_id == job_id
    assert plain_parsed.service_code == "solve"

    wh_id = uuid.uuid4()
    wh_msg = WebhookTaskMessage(
        job_id=job_id,
        webhook_id=wh_id,
        event="job.completed",
        attempt=2,
    )
    wh_parsed = WebhookTaskMessage.from_raw(wh_msg.to_json())
    assert wh_parsed.job_id == job_id
    assert wh_parsed.webhook_id == wh_id
    assert wh_parsed.event == "job.completed"
    assert wh_parsed.attempt == 2

    plain_res = normalize_service_result({"answer": "42"})
    assert plain_res.output == {"answer": "42"}
    assert plain_res.input_tokens == 0

    envelope_res = normalize_service_result(
        {
            "output": {"ok": True},
            "input_tokens": 120,
            "output_tokens": 30,
            "cost_usd": "0.00125",
            "step_logs": [{"step": "llm_call", "tokens_in": 120, "tokens_out": 30}],
        }
    )
    assert envelope_res.output == {"ok": True}
    assert envelope_res.cost_usd == Decimal("0.00125")
    assert len(envelope_res.step_logs) == 1
    assert envelope_res.step_logs[0].step == "llm_call"


async def test_redis_simple_list_and_webhook_retry_promotion():
    redis = await _get_redis_or_skip()
    suffix = uuid.uuid4().hex[:8]
    svc_a = f"test_a_{suffix}"
    svc_b = f"test_b_{suffix}"
    queue_client = RedisQueueClient(redis)

    job_a = uuid.uuid4()
    job_b = uuid.uuid4()
    wh_id = uuid.uuid4()

    try:
        await redis.delete(
            queue_name_for(svc_a),
            queue_name_for(svc_b),
            WEBHOOK_QUEUE_NAME,
            WEBHOOK_RETRY_ZSET_NAME,
        )

        await queue_client.enqueue_job(svc_a, job_a)
        await queue_client.enqueue_job(svc_b, job_b)

        first = await queue_client.dequeue_job([svc_a, svc_b], timeout=1)
        second = await queue_client.dequeue_job([svc_a, svc_b], timeout=1)
        empty = await queue_client.dequeue_job([svc_a, svc_b], timeout=1)

        assert first is not None and second is not None
        assert {(first.service_code, first.job_id), (second.service_code, second.job_id)} == {
            (svc_a, job_a),
            (svc_b, job_b),
        }
        assert empty is None

        due_task = WebhookTaskMessage(
            job_id=job_a,
            webhook_id=wh_id,
            event="job.completed",
            attempt=2,
        )
        future_task = WebhookTaskMessage(
            job_id=job_b,
            webhook_id=wh_id,
            event="job.failed",
            attempt=3,
        )
        await queue_client.schedule_webhook_retry(due_task, delay_seconds=0.0)
        await queue_client.schedule_webhook_retry(future_task, delay_seconds=60.0)

        promoted = await queue_client.promote_due_webhook_retries()
        assert promoted == 1

        popped_wh = await queue_client.dequeue_webhook(timeout=1)
        assert popped_wh is not None
        assert popped_wh.job_id == job_a
        assert popped_wh.attempt == 2
        assert await redis.zcard(WEBHOOK_RETRY_ZSET_NAME) == 1
    finally:
        await redis.delete(
            queue_name_for(svc_a),
            queue_name_for(svc_b),
            WEBHOOK_QUEUE_NAME,
            WEBHOOK_RETRY_ZSET_NAME,
        )
        await redis.aclose()


async def test_executor_claims_decrypts_persists_and_recovers(monkeypatch: pytest.MonkeyPatch):
    engine, session_factory = await _get_db_or_skip()
    redis = await _get_redis_or_skip()
    monkeypatch.setattr(
        settings,
        "encryption_master_key",
        Fernet.generate_key().decode("utf-8"),
    )

    suffix = uuid.uuid4().hex[:8]
    svc_code = f"echo_{suffix}"
    captured_configs: list[dict] = []

    class DummyEchoService(BaseAIService):
        service_code = svc_code

        async def execute(self, job_input: dict, config: dict) -> ServiceExecutionResult:
            captured_configs.append(config)
            if job_input.get("fail"):
                raise RuntimeError("Simulated provider failure")
            return ServiceExecutionResult(
                output={"echo": job_input.get("text"), "model": config.get("model")},
                model=config.get("model"),
                input_tokens=150,
                output_tokens=45,
                cached_tokens=10,
                credits=Decimal("1.50"),
                cost_usd=Decimal("0.000420"),
                usage_meta={"pages": 1},
                step_logs=[
                    StepLogData(
                        step="llm_call",
                        status=JobLogStatus.OK.value,
                        duration_ms=25,
                        tokens_in=150,
                        tokens_out=45,
                        credits=Decimal("1.50"),
                        cost_usd=Decimal("0.000420"),
                        detail={"chunk": 1},
                    )
                ],
            )

    SERVICE_REGISTRY[svc_code] = DummyEchoService
    queue_client = RedisQueueClient(redis)
    executor = JobExecutor(session_factory=session_factory, queue_client=queue_client)

    provider_ids: list[uuid.UUID] = []
    webhook_ids: list[uuid.UUID] = []
    job_ids: list[uuid.UUID] = []

    try:
        await redis.delete(WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)

        async with session_factory() as session:
            p_main = Provider(
                code=f"gem_{suffix}",
                name="Gemini Test",
                provider_type=ProviderType.GEMINI.value,
                encrypted_api_key="",
                key_hint="",
                is_active=True,
            )
            p_main.set_api_key("AIzaMainSecret1234")

            p_parse = Provider(
                code=f"llama_{suffix}",
                name="Llama Test",
                provider_type=ProviderType.LLAMACLOUD.value,
                encrypted_api_key="",
                key_hint="",
                is_active=True,
            )
            p_parse.set_api_key("llx-ParseSecret5678")

            hook = Webhook(
                service_code=svc_code,
                url="https://backend.example/hook",
                events=["job.completed", "job.failed"],
                is_active=True,
            )
            hook.set_secret("whsec_test")

            await ProviderRepository(session).create_many([p_main, p_parse])
            await WebhookRepository(session).create(hook)
            provider_ids.extend([p_main.id, p_parse.id])
            webhook_ids.append(hook.id)

            snapshot = {
                "provider_id": str(p_main.id),
                "model": "gemini-2.5-flash",
                "config": {"parse_provider_id": str(p_parse.id)},
            }
            ok_job = Job(
                external_id=f"ext_ok_{suffix}",
                service_code=svc_code,
                pipeline_type="llm",
                model="gemini-2.5-flash",
                status=JobStatus.QUEUED.value,
                input={"text": "hello"},
                config_snapshot=snapshot,
            )
            fail_job = Job(
                external_id=f"ext_fail_{suffix}",
                service_code=svc_code,
                pipeline_type="llm",
                model="gemini-2.5-flash",
                status=JobStatus.QUEUED.value,
                input={"fail": True},
                config_snapshot=snapshot,
            )
            stale_job = Job(
                external_id=f"ext_stale_{suffix}",
                service_code=svc_code,
                pipeline_type="llm",
                model="gemini-2.5-flash",
                status=JobStatus.RUNNING.value,
                input={"text": "stale"},
                config_snapshot=snapshot,
                created_at=datetime.now(timezone.utc) - timedelta(hours=2),
            )
            await JobRepository(session).create_many([ok_job, fail_job, stale_job])
            job_ids.extend([ok_job.id, fail_job.id, stale_job.id])
            await session.commit()

        # 1. Thành công + atomic claim
        done_job = await executor.execute_job(ok_job.id)
        assert done_job is not None
        assert done_job.status == JobStatus.SUCCEEDED.value
        assert done_job.output == {"echo": "hello", "model": "gemini-2.5-flash"}
        assert done_job.input_tokens == 150
        assert done_job.output_tokens == 45
        assert done_job.cached_tokens == 10
        assert done_job.credits == Decimal("1.50")
        assert done_job.cost_usd == Decimal("0.000420")
        assert done_job.webhook_status == WebhookStatus.PENDING.value

        # Chạy lại cùng job_id phải bị bỏ qua vì không còn ở trạng thái queued
        assert await executor.execute_job(ok_job.id) is None

        assert len(captured_configs) == 1
        assert captured_configs[0]["api_key"] == "AIzaMainSecret1234"
        assert captured_configs[0]["parse_provider"]["api_key"] == "llx-ParseSecret5678"

        # Kiểm tra webhook task đã được đẩy sang ai:queue:webhook
        wh_msg = await queue_client.dequeue_webhook(timeout=1)
        assert wh_msg is not None
        assert wh_msg.job_id == ok_job.id
        assert wh_msg.event == "job.completed"

        # 2. Thất bại trong service
        failed_job = await executor.execute_job(fail_job.id)
        assert failed_job is not None
        assert failed_job.status == JobStatus.FAILED.value
        assert "Simulated provider failure" in (failed_job.error or "")
        wh_fail_msg = await queue_client.dequeue_webhook(timeout=1)
        assert wh_fail_msg is not None
        assert wh_fail_msg.job_id == fail_job.id
        assert wh_fail_msg.event == "job.failed"

        # 3. Thu hồi job kẹt running
        recovered = await executor.recover_stale_running_jobs(stale_after_seconds=300)
        assert recovered == 1
        async with session_factory() as session:
            reloaded_stale = await JobRepository(session).get_by_id(stale_job.id)
            assert reloaded_stale is not None
            assert reloaded_stale.status == JobStatus.FAILED.value
            logs = await JobLogRepository(session).list_by_job_id(stale_job.id)
            assert any(log.step == "recovery" for log in logs)
    finally:
        SERVICE_REGISTRY.pop(svc_code, None)
        await redis.delete(WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)
        await redis.aclose()
        async with session_factory() as cleanup:
            if job_ids:
                await cleanup.execute(delete(JobLog).where(JobLog.job_id.in_(job_ids)))
                await cleanup.execute(delete(Job).where(Job.id.in_(job_ids)))
            if webhook_ids:
                await cleanup.execute(delete(Webhook).where(Webhook.id.in_(webhook_ids)))
            if provider_ids:
                await cleanup.execute(delete(Provider).where(Provider.id.in_(provider_ids)))
            await cleanup.commit()
        await engine.dispose()


async def test_webhook_dispatcher_hmac_and_separate_retry_queue(monkeypatch: pytest.MonkeyPatch):
    engine, session_factory = await _get_db_or_skip()
    redis = await _get_redis_or_skip()
    monkeypatch.setattr(
        settings,
        "encryption_master_key",
        Fernet.generate_key().decode("utf-8"),
    )

    suffix = uuid.uuid4().hex[:8]
    svc_code = f"wh_{suffix}"
    requests_seen: list[tuple[dict[str, str], bytes]] = []
    responses = iter([500, 200, 400])

    async def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append((dict(request.headers), request.content))
        code = next(responses)
        return httpx.Response(code, json={"received": code})

    queue_client = RedisQueueClient(redis)
    webhook_ids: list[uuid.UUID] = []
    job_ids: list[uuid.UUID] = []

    try:
        await redis.delete(WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)

        async with session_factory() as session:
            hook = Webhook(
                service_code=svc_code,
                url="https://backend.example/callback",
                events=["job.completed", "job.failed"],
                is_active=True,
            )
            hook.set_secret("super_webhook_secret")
            await WebhookRepository(session).create(hook)
            webhook_ids.append(hook.id)

            job_retry_ok = Job(
                external_id=f"ext_wh_1_{suffix}",
                service_code=svc_code,
                pipeline_type="llm",
                model="gemini-2.5-flash",
                status=JobStatus.SUCCEEDED.value,
                input={"x": 1},
                config_snapshot={},
                output={"ok": True},
                webhook_status=WebhookStatus.PENDING.value,
            )
            job_bad_400 = Job(
                external_id=f"ext_wh_2_{suffix}",
                service_code=svc_code,
                pipeline_type="llm",
                model="gemini-2.5-flash",
                status=JobStatus.FAILED.value,
                input={"x": 2},
                config_snapshot={},
                error="Bad input",
                webhook_status=WebhookStatus.PENDING.value,
            )
            await JobRepository(session).create_many([job_retry_ok, job_bad_400])
            job_ids.extend([job_retry_ok.id, job_bad_400.id])
            await session.commit()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            dispatcher = WebhookDispatcher(
                session_factory=session_factory,
                queue_client=queue_client,
                http_client=http_client,
                max_retries=2,
                retry_base_delay_seconds=0.0,
            )

            # Lần 1 gặp HTTP 500 -> đẩy sang ai:zset:webhook:retry, job vẫn pending
            outcome1 = await dispatcher.process_task(
                WebhookTaskMessage(
                    job_id=job_retry_ok.id,
                    webhook_id=hook.id,
                    event="job.completed",
                    attempt=1,
                )
            )
            assert outcome1 == "retrying"
            assert await redis.zcard(WEBHOOK_RETRY_ZSET_NAME) == 1

            async with session_factory() as session:
                j1 = await JobRepository(session).get_by_id(job_retry_ok.id)
                assert j1 is not None and j1.webhook_status == WebhookStatus.PENDING.value

            # Promote từ retry ZSET sang ai:queue:webhook và xử lý lần 2 (HTTP 200)
            assert await queue_client.promote_due_webhook_retries() == 1
            retry_task = await queue_client.dequeue_webhook(timeout=1)
            assert retry_task is not None and retry_task.attempt == 2

            outcome2 = await dispatcher.process_task(retry_task)
            assert outcome2 == "delivered"

            async with session_factory() as session:
                j1 = await JobRepository(session).get_by_id(job_retry_ok.id)
                assert j1 is not None and j1.webhook_status == WebhookStatus.DELIVERED.value
                logs = await JobLogRepository(session).list_by_job_id(job_retry_ok.id)
                assert [(l.attempt, l.status) for l in logs] == [
                    (1, JobLogStatus.RETRYING.value),
                    (2, JobLogStatus.OK.value),
                ]

            # Kiểm tra chữ ký HMAC-SHA256 khớp raw body
            headers_2, body_2 = requests_seen[1]
            expected_sig = sign_webhook_payload("super_webhook_secret", body_2)
            assert headers_2["x-webhook-signature"] == expected_sig
            assert headers_2["x-webhook-event"] == "job.completed"
            assert headers_2["x-webhook-attempt"] == "2"
            parsed_body = json.loads(body_2.decode("utf-8"))
            assert parsed_body["job_id"] == str(job_retry_ok.id)
            assert parsed_body["output"] == {"ok": True}

            # HTTP 400 -> không retry, fail ngay
            outcome_400 = await dispatcher.process_task(
                WebhookTaskMessage(
                    job_id=job_bad_400.id,
                    webhook_id=hook.id,
                    event="job.failed",
                    attempt=1,
                )
            )
            assert outcome_400 == "failed"
            assert await redis.zcard(WEBHOOK_RETRY_ZSET_NAME) == 0
            async with session_factory() as session:
                j2 = await JobRepository(session).get_by_id(job_bad_400.id)
                assert j2 is not None and j2.webhook_status == WebhookStatus.FAILED.value
    finally:
        await redis.delete(WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)
        await redis.aclose()
        async with session_factory() as cleanup:
            if job_ids:
                await cleanup.execute(delete(JobLog).where(JobLog.job_id.in_(job_ids)))
                await cleanup.execute(delete(Job).where(Job.id.in_(job_ids)))
            if webhook_ids:
                await cleanup.execute(delete(Webhook).where(Webhook.id.in_(webhook_ids)))
            await cleanup.commit()
        await engine.dispose()


async def test_worker_runner_run_once_end_to_end():
    engine, session_factory = await _get_db_or_skip()
    redis = await _get_redis_or_skip()

    suffix = uuid.uuid4().hex[:8]
    svc_code = f"runner_{suffix}"

    class RunnerTestService(BaseAIService):
        service_code = svc_code

        async def execute(self, job_input: dict, config: dict) -> dict:
            return {"sum": int(job_input["a"]) + int(job_input["b"])}

    SERVICE_REGISTRY[svc_code] = RunnerTestService
    queue_client = RedisQueueClient(redis)
    runner = WorkerRunner(
        queue_client=queue_client,
        session_factory=session_factory,
        service_codes=[svc_code],
    )
    job_ids: list[uuid.UUID] = []

    try:
        await redis.delete(queue_name_for(svc_code), WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)

        async with session_factory() as session:
            job = Job(
                service_code=svc_code,
                pipeline_type="direct",
                model=None,
                status=JobStatus.QUEUED.value,
                input={"a": 7, "b": 8},
                config_snapshot={},
            )
            await JobRepository(session).create(job)
            job_ids.append(job.id)
            await session.commit()

        await queue_client.enqueue_job(svc_code, job.id)
        processed = await runner.run_once_job()
        assert processed is True

        async with session_factory() as session:
            saved = await JobRepository(session).get_by_id(job.id)
            assert saved is not None
            assert saved.status == JobStatus.SUCCEEDED.value
            assert saved.output == {"sum": 15}
            assert saved.webhook_status is None
    finally:
        SERVICE_REGISTRY.pop(svc_code, None)
        await redis.delete(queue_name_for(svc_code), WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)
        await redis.aclose()
        async with session_factory() as cleanup:
            if job_ids:
                await cleanup.execute(delete(JobLog).where(JobLog.job_id.in_(job_ids)))
                await cleanup.execute(delete(Job).where(Job.id.in_(job_ids)))
            await cleanup.commit()
        await engine.dispose()


async def test_multi_webhook_aggregation_and_runner_loop():
    import asyncio

    engine, session_factory = await _get_db_or_skip()
    redis = await _get_redis_or_skip()

    suffix = uuid.uuid4().hex[:8]
    svc_code = f"multi_{suffix}"

    class QuickService(BaseAIService):
        service_code = svc_code

        async def execute(self, job_input: dict, config: dict) -> dict:
            return {"ok": True}

    SERVICE_REGISTRY[svc_code] = QuickService
    queue_client = RedisQueueClient(redis)

    hook_ids: list[uuid.UUID] = []
    job_ids: list[uuid.UUID] = []

    try:
        await redis.delete(queue_name_for(svc_code), WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)

        async with session_factory() as session:
            wh1 = Webhook(
                service_code=svc_code,
                url="https://backend.example/hook-1",
                events=["job.completed"],
                is_active=True,
            )
            wh2 = Webhook(
                service_code=svc_code,
                url="https://backend.example/hook-2",
                events=["job.completed"],
                is_active=True,
            )
            await WebhookRepository(session).create_many([wh1, wh2])
            hook_ids.extend([wh1.id, wh2.id])

            job = Job(
                service_code=svc_code,
                pipeline_type="direct",
                model=None,
                status=JobStatus.QUEUED.value,
                input={},
                config_snapshot={},
            )
            await JobRepository(session).create(job)
            job_ids.append(job.id)
            await session.commit()

        async def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url).endswith("/hook-1"):
                return httpx.Response(200, json={"ok": True})
            # hook-2 fail lần đầu, pass lần 2
            attempt = int(request.headers.get("x-webhook-attempt", "1"))
            return httpx.Response(503 if attempt == 1 else 200, json={"attempt": attempt})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            dispatcher = WebhookDispatcher(
                session_factory=session_factory,
                queue_client=queue_client,
                http_client=http_client,
                max_retries=2,
                retry_base_delay_seconds=0.0,
            )

            # Chạy WorkerRunner loop thật cho job + graceful stop
            runner = WorkerRunner(
                queue_client=queue_client,
                session_factory=session_factory,
                service_codes=[svc_code],
                poll_timeout_seconds=1,
                retry_poll_interval_seconds=0.2,
                stale_job_timeout_seconds=0,
            )
            runner.webhook_dispatcher = dispatcher

            await queue_client.enqueue_job(svc_code, job.id)
            runner_task = asyncio.create_task(runner.run())

            # Chờ tới khi job xong và cả 2 webhook đều delivered
            deadline = asyncio.get_running_loop().time() + 8.0
            final_job = None
            while asyncio.get_running_loop().time() < deadline:
                async with session_factory() as session:
                    current = await JobRepository(session).get_by_id(job.id)
                    if (
                        current is not None
                        and current.status == JobStatus.SUCCEEDED.value
                        and current.webhook_status == WebhookStatus.DELIVERED.value
                    ):
                        final_job = current
                        break
                await asyncio.sleep(0.1)

            runner.request_stop()
            await asyncio.wait_for(runner_task, timeout=5.0)

            assert final_job is not None
            assert final_job.webhook_status == WebhookStatus.DELIVERED.value
            async with session_factory() as session:
                logs = await JobLogRepository(session).list_by_job_id(job.id)
                wh_logs = [l for l in logs if l.step == "webhook"]
                # hook-1: ok (attempt 1); hook-2: retrying (attempt 1), ok (attempt 2)
                assert len(wh_logs) == 3
                assert sum(1 for l in wh_logs if l.status == JobLogStatus.OK.value) == 2
                assert sum(1 for l in wh_logs if l.status == JobLogStatus.RETRYING.value) == 1
    finally:
        SERVICE_REGISTRY.pop(svc_code, None)
        await redis.delete(queue_name_for(svc_code), WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)
        await redis.aclose()
        async with session_factory() as cleanup:
            if job_ids:
                await cleanup.execute(delete(JobLog).where(JobLog.job_id.in_(job_ids)))
                await cleanup.execute(delete(Job).where(Job.id.in_(job_ids)))
            if hook_ids:
                await cleanup.execute(delete(Webhook).where(Webhook.id.in_(hook_ids)))
            await cleanup.commit()
        await engine.dispose()
