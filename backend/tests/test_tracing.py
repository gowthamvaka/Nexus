from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)

from backend.app.tracing import Tracing, trace_id


def test_trace_context_and_database_spans_exclude_sql_values():
    exporter = InMemorySpanExporter()
    tracing = Tracing(exporter)
    parent = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
    with tracing.request({"traceparent": parent}, "GET") as span:
        assert trace_id(span) == "0af7651916cd43dd8448eb211c80319c"
        with tracing.query("select * from users where password='private'"):
            pass
    child, root = exporter.get_finished_spans()
    assert child.kind == SpanKind.CLIENT
    assert child.parent.span_id == root.context.span_id
    assert root.parent.span_id == int("b7ad6b7169203331", 16)
    assert "private" not in str(child.attributes)
    tracing.provider.shutdown()


def test_otlp_http_export(monkeypatch):
    received = []

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Collector)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv(
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        f"http://127.0.0.1:{server.server_port}/v1/traces",
    )
    monkeypatch.setenv("NEXUS_TRACE_SAMPLE_RATIO", "1")
    tracing = Tracing()
    try:
        with tracing.request({}, "GET"):
            with tracing.query("SELECT secret FROM data"):
                pass
        assert tracing.provider.force_flush(timeout_millis=5000)
        payload = ExportTraceServiceRequest.FromString(b"".join(received))
        spans = payload.resource_spans[0].scope_spans[0].spans
        assert {s.name for s in spans} == {"HTTP GET", "PostgreSQL SELECT"}
    finally:
        tracing.provider.shutdown()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
