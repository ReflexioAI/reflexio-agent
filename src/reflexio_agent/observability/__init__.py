from functools import lru_cache

from opentelemetry import trace


@lru_cache
def tracer(endpoint):
    if not endpoint:
        return trace.NoOpTracerProvider().get_tracer("reflexio")
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=2)))
    return provider.get_tracer("reflexio")


def span(endpoint, name):
    return tracer(endpoint).start_as_current_span(
        name, record_exception=False, set_status_on_exception=False
    )
