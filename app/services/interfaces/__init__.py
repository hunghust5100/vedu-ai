"""Re-export các Service Interfaces."""

from app.services.interfaces.job_service import IJobService
from app.services.interfaces.outbox_service import IOutboxService
from app.services.interfaces.provider_service import IProviderService
from app.services.interfaces.service_config_service import IServiceConfigService
from app.services.interfaces.webhook_service import IWebhookService

__all__ = [
    "IJobService",
    "IOutboxService",
    "IProviderService",
    "IServiceConfigService",
    "IWebhookService",
]
