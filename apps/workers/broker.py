import dramatiq
from dramatiq.brokers.redis import RedisBroker

from backend.core.config import get_settings


def configure_broker() -> RedisBroker:
    settings = get_settings()
    # Files held by a worker that died go back in the queue within about a minute.
    # The default looks for them so rarely that a file can hang for a quarter of an hour.
    broker = RedisBroker(url=settings.redis_url, maintenance_chance=50_000)
    dramatiq.set_broker(broker)
    return broker


broker = configure_broker()
