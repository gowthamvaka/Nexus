"""Request and database spans with optional OTLP export."""

from contextlib import contextmanager
import os

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator


class Tracing:
    def __init__(self, exporter=None):
        ratio = float(os.getenv("NEXUS_TRACE_SAMPLE_RATIO", "1"))
        if not 0 <= ratio <= 1:
            raise ValueError("NEXUS_TRACE_SAMPLE_RATIO must be between 0 and 1")
        self.provider = TracerProvider(
            resource=Resource.create({"service.name": "supplychain-nexus"}),
            sampler=ParentBased(TraceIdRatioBased(ratio)),
        )
        endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
        if exporter is not None:
            self.provider.add_span_processor(SimpleSpanProcessor(exporter))
        elif endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            self.provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint))
            )
        self.tracer = self.provider.get_tracer("nexus")
        self.propagator = TraceContextTextMapPropagator()

    @contextmanager
    def request(self, headers, method):
        parent = self.propagator.extract(dict(headers))
        with self.tracer.start_as_current_span(
            "HTTP " + method,
            context=parent,
            kind=SpanKind.SERVER,
            attributes={"http.request.method": method},
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                yield span
            except BaseException:
                span.set_status(Status(StatusCode.ERROR))
                raise

    @contextmanager
    def query(self, sql):
        operation = sql.lstrip().split(None, 1)[0].upper()
        if operation not in {"SELECT", "INSERT", "UPDATE", "DELETE", "WITH", "SET"}:
            operation = "OTHER"
        with self.tracer.start_as_current_span(
            "PostgreSQL " + operation,
            kind=SpanKind.CLIENT,
            attributes={"db.system": "postgresql", "db.operation": operation},
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                yield
            except BaseException:
                span.set_status(Status(StatusCode.ERROR))
                raise


def trace_id(span):
    context = span.get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


tracing = Tracing()
