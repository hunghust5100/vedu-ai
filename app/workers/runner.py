"""Worker Runner chạy vòng lặp Redis cho AI Jobs, Webhook Dispatcher và Retry Promoter."""

from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.core.http import close_http_client
from app.core.redis import close_redis, get_redis
from app.core.storage import close_storage_client
from app.services import SERVICE_REGISTRY
import app.services.ocr  # noqa: F401 - Đăng ký OCRService vào SERVICE_REGISTRY
from app.workers.executor import JobExecutor
from app.workers.outbox import OutboxRelay
from app.workers.queue import RedisQueueClient
from app.workers.webhook import WebhookDispatcher

logger = logging.getLogger(__name__)


def resolve_worker_services(configured: Sequence[str] | None = None) -> list[str]:
    """Xác định danh sách service_code mà worker sẽ lắng nghe queue."""
    if configured:
        return [s.strip() for s in configured if s and s.strip()]
    if settings.worker_service_list:
        return settings.worker_service_list
    return sorted(SERVICE_REGISTRY.keys())


class WorkerRunner:
    """Quản lý lifecycle của AI Job Worker, Webhook Worker và Retry Promoter."""

    def __init__(
        self,
        *,
        queue_client: RedisQueueClient,
        session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
        service_codes: Sequence[str] | None = None,
        job_concurrency: int | None = None,
        webhook_concurrency: int | None = None,
        poll_timeout_seconds: int | None = None,
        retry_poll_interval_seconds: float | None = None,
        stale_job_timeout_seconds: int | None = None,
        stale_recovery_interval_seconds: int | None = None,
        outbox_enabled: bool | None = None,
        outbox_poll_interval_seconds: float | None = None,
        outbox_maintenance_interval_seconds: int | None = None,
    ) -> None:
        self.queue_client = queue_client
        self.session_factory = session_factory
        self._explicit_service_codes = list(service_codes) if service_codes is not None else None
        self.job_concurrency = (
            settings.worker_concurrency if job_concurrency is None else job_concurrency
        )
        self.webhook_concurrency = (
            settings.webhook_concurrency if webhook_concurrency is None else webhook_concurrency
        )
        self.poll_timeout_seconds = (
            settings.worker_poll_timeout_seconds
            if poll_timeout_seconds is None
            else poll_timeout_seconds
        )
        self.retry_poll_interval_seconds = (
            settings.webhook_retry_poll_interval_seconds
            if retry_poll_interval_seconds is None
            else retry_poll_interval_seconds
        )
        self.stale_job_timeout_seconds = (
            settings.worker_stale_job_timeout_seconds
            if stale_job_timeout_seconds is None
            else stale_job_timeout_seconds
        )
        self.stale_recovery_interval_seconds = (
            settings.worker_stale_recovery_interval_seconds
            if stale_recovery_interval_seconds is None
            else stale_recovery_interval_seconds
        )
        self.outbox_enabled = settings.outbox_enabled if outbox_enabled is None else bool(outbox_enabled)
        self.outbox_poll_interval_seconds = (
            settings.outbox_poll_interval_seconds
            if outbox_poll_interval_seconds is None
            else float(outbox_poll_interval_seconds)
        )
        self.outbox_maintenance_interval_seconds = (
            settings.outbox_maintenance_interval_seconds
            if outbox_maintenance_interval_seconds is None
            else int(outbox_maintenance_interval_seconds)
        )

        self.executor = JobExecutor(
            session_factory=session_factory,
            queue_client=queue_client,
        )
        self.webhook_dispatcher = WebhookDispatcher(
            session_factory=session_factory,
            queue_client=queue_client,
        )
        self.outbox_relay = OutboxRelay(
            session_factory=session_factory,
            queue_client=queue_client,
        )
        self._stop_event = asyncio.Event()
        self._in_flight: set[asyncio.Task[object]] = set()

    def request_stop(self) -> None:
        self._stop_event.set()

    def _track_task(self, task: asyncio.Task[object]) -> None:
        self._in_flight.add(task)
        task.add_done_callback(self._in_flight.discard)

    async def run_once_job(self) -> bool:
        """Lấy và xử lý tối đa 1 AI job từ Redis (hữu ích cho kiểm thử)."""
        services = resolve_worker_services(self._explicit_service_codes)
        if not services:
            return False
        msg = await self.queue_client.dequeue_job(services, timeout=1)
        if msg is None:
            return False
        await self.executor.execute_job(msg.job_id)
        return True

    async def run_once_webhook(self) -> bool:
        """Promote retry tới hạn và xử lý tối đa 1 webhook task (hữu ích cho kiểm thử)."""
        await self.queue_client.promote_due_webhook_retries()
        task = await self.queue_client.dequeue_webhook(timeout=1)
        if task is None:
            return False
        await self.webhook_dispatcher.process_task(task)
        return True

    async def _job_loop(self) -> None:
        semaphore = asyncio.Semaphore(max(1, self.job_concurrency))
        while not self._stop_event.is_set():
            services = resolve_worker_services(self._explicit_service_codes)
            if not services:
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=1.0)
                except TimeoutError:
                    pass
                continue

            await semaphore.acquire()
            if self._stop_event.is_set():
                semaphore.release()
                break

            try:
                msg = await self.queue_client.dequeue_job(
                    services,
                    timeout=self.poll_timeout_seconds,
                )
            except Exception as exc:
                semaphore.release()
                logger.exception("Lỗi khi đọc job queue Redis: %s", exc)
                await asyncio.sleep(1.0)
                continue

            if msg is None:
                semaphore.release()
                continue

            async def _run_job(job_id=msg.job_id) -> None:
                try:
                    await self.executor.execute_job(job_id)
                finally:
                    semaphore.release()

            self._track_task(asyncio.create_task(_run_job(), name=f"job-{msg.job_id}"))

    async def _webhook_loop(self) -> None:
        semaphore = asyncio.Semaphore(max(1, self.webhook_concurrency))
        while not self._stop_event.is_set():
            await semaphore.acquire()
            if self._stop_event.is_set():
                semaphore.release()
                break

            try:
                task = await self.queue_client.dequeue_webhook(
                    timeout=self.poll_timeout_seconds,
                )
            except Exception as exc:
                semaphore.release()
                logger.exception("Lỗi khi đọc webhook queue Redis: %s", exc)
                await asyncio.sleep(1.0)
                continue

            if task is None:
                semaphore.release()
                continue

            async def _run_webhook(wh_task=task) -> None:
                try:
                    await self.webhook_dispatcher.process_task(wh_task)
                finally:
                    semaphore.release()

            self._track_task(
                asyncio.create_task(_run_webhook(), name=f"webhook-{task.job_id}-{task.attempt}")
            )

    async def _webhook_retry_promoter_loop(self) -> None:
        interval = max(0.2, self.retry_poll_interval_seconds)
        while not self._stop_event.is_set():
            try:
                promoted = await self.queue_client.promote_due_webhook_retries()
                if promoted > 0:
                    logger.debug("Đã đẩy %d webhook retry tới hạn vào %s", promoted, "ai:queue:webhook")
            except Exception as exc:
                logger.exception("Lỗi khi promote webhook retry: %s", exc)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
            except TimeoutError:
                pass

    async def run_once_outbox(self) -> int:
        """Chạy 1 lượt relay sự kiện outbox tới hạn (hữu ích cho kiểm thử)."""
        return await self.outbox_relay.process_due_batch()

    async def _outbox_relay_loop(self) -> None:
        interval = max(0.1, self.outbox_poll_interval_seconds)
        while not self._stop_event.is_set():
            processed = 0
            try:
                processed = await self.outbox_relay.process_due_batch()
            except Exception as exc:
                logger.exception("Lỗi khi relay outbox events: %s", exc)
            if processed >= self.outbox_relay.batch_size:
                continue
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
            except TimeoutError:
                pass

    async def _outbox_maintenance_loop(self) -> None:
        interval = max(10, int(self.outbox_maintenance_interval_seconds))
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                break
            except TimeoutError:
                pass
            try:
                recovered, purged = await self.outbox_relay.run_maintenance()
                if recovered or purged:
                    logger.info(
                        "Outbox maintenance: thu hồi %d lock kẹt, dọn %d event cũ",
                        recovered,
                        purged,
                    )
            except Exception as exc:
                logger.exception("Lỗi khi chạy outbox maintenance: %s", exc)

    async def _stale_job_recovery_loop(self) -> None:
        interval = max(10, int(self.stale_recovery_interval_seconds))
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                break
            except TimeoutError:
                pass
            try:
                recovered = await self.executor.recover_stale_running_jobs(
                    stale_after_seconds=self.stale_job_timeout_seconds,
                )
                if recovered:
                    logger.warning("Đã thu hồi định kỳ %d job bị kẹt ở trạng thái running", recovered)
            except Exception as exc:
                logger.exception("Lỗi khi thu hồi stale running jobs: %s", exc)

    async def run(self) -> None:
        """Chạy đồng thời các vòng lặp worker cho tới khi nhận tín hiệu dừng."""
        await self.queue_client.ping()
        if self.stale_job_timeout_seconds > 0:
            recovered = await self.executor.recover_stale_running_jobs(
                stale_after_seconds=self.stale_job_timeout_seconds,
            )
            if recovered:
                logger.warning("Đã thu hồi %d job bị kẹt ở trạng thái running", recovered)

        if self.outbox_enabled:
            recovered_locks, purged = await self.outbox_relay.run_maintenance()
            if recovered_locks or purged:
                logger.info(
                    "Outbox startup maintenance: thu hồi %d lock kẹt, dọn %d event cũ",
                    recovered_locks,
                    purged,
                )

        logger.info(
            "Worker khởi động (services=%s, job_concurrency=%d, webhook_concurrency=%d, outbox=%s)",
            resolve_worker_services(self._explicit_service_codes) or ["<auto>"],
            self.job_concurrency,
            self.webhook_concurrency,
            self.outbox_enabled,
        )

        loops = [
            asyncio.create_task(self._job_loop(), name="ai-job-loop"),
            asyncio.create_task(self._webhook_loop(), name="webhook-loop"),
            asyncio.create_task(self._webhook_retry_promoter_loop(), name="webhook-retry-promoter"),
        ]
        if self.outbox_enabled:
            loops.append(asyncio.create_task(self._outbox_relay_loop(), name="outbox-relay"))
            if self.outbox_maintenance_interval_seconds > 0:
                loops.append(
                    asyncio.create_task(self._outbox_maintenance_loop(), name="outbox-maintenance")
                )
        if self.stale_job_timeout_seconds > 0 and self.stale_recovery_interval_seconds > 0:
            loops.append(
                asyncio.create_task(self._stale_job_recovery_loop(), name="stale-job-recovery")
            )
        try:
            await self._stop_event.wait()
        finally:
            for loop_task in loops:
                loop_task.cancel()
            await asyncio.gather(*loops, return_exceptions=True)

            if self._in_flight:
                logger.info("Đang chờ %d task đang chạy hoàn tất...", len(self._in_flight))
                await asyncio.gather(*list(self._in_flight), return_exceptions=True)


async def run_worker() -> None:
    """Entrypoint chạy worker độc lập."""
    logging.basicConfig(
        level=logging.DEBUG if settings.debug else logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    redis_client = get_redis()
    queue_client = RedisQueueClient(redis_client)
    runner = WorkerRunner(queue_client=queue_client)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, runner.request_stop)
        except NotImplementedError:
            pass

    try:
        await runner.run()
    finally:
        await close_http_client()
        close_storage_client()
        await close_redis()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_worker())
