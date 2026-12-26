from contextlib import contextmanager
from typing import Iterator

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from backend.core.config import get_settings

_INITIALIZED = False


def init_telemetry(service_name: str | None = None) -> trace.Tracer:
    """Initialize OpenTelemetry tracer provider once per process."""
    global _INITIALIZED
    settings = get_settings()
    name = service_name or settings.otel_service_name
    if not _INITIALIZED:
        resource = Resource.create({"service.name": name})
        provider = TracerProvider(resource=resource)
        trace.set_tracer_provider(provider)
        _INITIALIZED = True
    return trace.get_tracer(name)


def get_tracer(name: str = "gnapak") -> trace.Tracer:
    """Get a tracer instance."""
    init_telemetry()
    return trace.get_tracer(name)


@contextmanager
def traced_span(name: str, attributes: dict[str, object] | None = None) -> Iterator[trace.Span]:
    """Context manager wrapping an OpenTelemetry span with safe attributes."""
    tracer = get_tracer()
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, value in attributes.items():
                if value is not None:
                    span.set_attribute(key, str(value) if not isinstance(value, (bool, int, float)) else value)
        yield span
