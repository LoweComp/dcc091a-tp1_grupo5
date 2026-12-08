import json
import logging
import os
import socket
import sys
import time
from datetime import datetime, timezone

import psycopg2
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "backend-api")
OTEL_ENDPOINT = os.getenv(
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "http://otel-collector.telemetry.svc.cluster.local:4318/v1/traces",
)

# 1. OpenTelemetry Tracing
resource = Resource(attributes={"service.name": SERVICE_NAME, "service.version": APP_VERSION})
provider = TracerProvider(resource=resource)
if os.getenv("DISABLE_OTEL", "false").lower() != "true":
    processor = BatchSpanProcessor(OTLPSpanExporter(endpoint=OTEL_ENDPOINT, timeout=2))
    provider.add_span_processor(processor)
trace.set_tracer_provider(provider)
tracer = trace.get_tracer(__name__)
propagator = TraceContextTextMapPropagator()

# 2. Logs Estruturados em JSON (Loki)
logger = logging.getLogger(SERVICE_NAME)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler(sys.stdout)
logger.addHandler(handler)

def log_json(level: str, message: str, trace_id: str = "0" * 32, **extra):
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": level,
        "service": SERVICE_NAME,
        "trace_id": trace_id,
        "message": message,
        **extra,
    }
    logger.info(json.dumps(payload))

# 3. Métricas RED (Prometheus)
REQUEST_COUNT = Counter(
    "http_requests_total",
    "Total de requisicoes HTTP",
    ["method", "endpoint", "status"],
)
REQUEST_ERRORS = Counter(
    "http_requests_errors_total",
    "Total de erros HTTP 5xx",
    ["method", "endpoint", "status"],
)
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Duracao das requisicoes HTTP em segundos",
    ["method", "endpoint"],
    buckets=[0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1.0, 2.5, 5.0],
)

app = FastAPI(title="DCC091A TP3 API", version=APP_VERSION)

def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "192.168.56.40"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "tp3_db"),
        user=os.getenv("DB_USER", "app_user"),
        password=os.getenv("DB_PASSWORD", "app_secret_pass"),
        connect_timeout=3,
    )

@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    if request.url.path == "/metrics":
        return await call_next(request)

    ctx = propagator.extract(carrier=dict(request.headers))
    start_time = time.perf_counter()

    with tracer.start_as_current_span(f"{request.method} {request.url.path}", context=ctx) as span:
        span_ctx = span.get_span_context()
        trace_id = format(span_ctx.trace_id, "032x") if span_ctx.is_valid else "0" * 32

        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception as exc:
            status_code = 500
            span.record_exception(exc)
            duration = time.perf_counter() - start_time
            REQUEST_COUNT.labels(request.method, request.url.path, str(status_code)).inc()
            REQUEST_ERRORS.labels(request.method, request.url.path, str(status_code)).inc()
            REQUEST_LATENCY.labels(request.method, request.url.path).observe(duration)
            log_json("ERROR", f"Unhandled exception: {exc}", trace_id=trace_id, path=request.url.path, status=500)
            return JSONResponse(status_code=500, content={"error": str(exc), "trace_id": trace_id})

        duration = time.perf_counter() - start_time
        REQUEST_COUNT.labels(request.method, request.url.path, str(status_code)).inc()
        REQUEST_LATENCY.labels(request.method, request.url.path).observe(duration)

        if status_code >= 500:
            REQUEST_ERRORS.labels(request.method, request.url.path, str(status_code)).inc()
            level = "ERROR"
        elif status_code >= 400:
            level = "WARN"
        else:
            level = "INFO"

        response.headers["X-Trace-ID"] = trace_id
        log_json(
            level,
            f"{request.method} {request.url.path} -> {status_code}",
            trace_id=trace_id,
            status=status_code,
            duration_ms=round(duration * 1000, 2),
        )
        return response

@app.get("/")
@app.get("/api/info")
def info():
    return {
        "service": SERVICE_NAME,
        "version": APP_VERSION,
        "pod": socket.gethostname(),
        "status": "operational",
    }

@app.get("/api/v1/dados")
def consultar_dados():
    current_span = trace.get_current_span()
    trace_id = format(current_span.get_span_context().trace_id, "032x")

    with tracer.start_as_current_span("postgres.query.dados") as db_span:
        db_span.set_attribute("db.system", "postgresql")
        db_span.set_attribute("net.peer.name", os.getenv("DB_HOST", "192.168.56.40"))
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("CREATE TABLE IF NOT EXISTS registros (id SERIAL PRIMARY KEY, criado_em TIMESTAMP DEFAULT NOW());")
            cur.execute("INSERT INTO registros DEFAULT VALUES RETURNING id, criado_em;")
            row = cur.fetchone()
            conn.commit()
            cur.close()
            conn.close()
            return {"status": "ok", "registro_id": row[0], "timestamp": str(row[1]), "trace_id": trace_id}
        except Exception as e:
            db_span.record_exception(e)
            log_json("ERROR", f"Database error on VM4: {e}", trace_id=trace_id)
            return JSONResponse(status_code=500, content={"error": "Database failure", "detail": str(e), "trace_id": trace_id})

@app.get("/api/v1/lento")
def consulta_lenta():
    current_span = trace.get_current_span()
    trace_id = format(current_span.get_span_context().trace_id, "032x")

    with tracer.start_as_current_span("postgres.query.slow_operation") as db_span:
        db_span.set_attribute("db.system", "postgresql")
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("SELECT pg_sleep(2.5);")
            cur.close()
            conn.close()
            return {"status": "slow_completed", "delay_seconds": 2.5, "trace_id": trace_id}
        except Exception as e:
            db_span.record_exception(e)
            log_json("ERROR", f"Slow query error: {e}", trace_id=trace_id)
            return JSONResponse(status_code=500, content={"error": str(e), "trace_id": trace_id})

@app.get("/healthz/liveness")
def liveness():
    return {"status": "alive"}

@app.get("/healthz/readiness")
def readiness():
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT 1;")
        cur.close()
        conn.close()
        return {"status": "ready"}
    except Exception as e:
        return JSONResponse(status_code=503, content={"status": "not_ready", "reason": str(e)})

@app.get("/metrics")
def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)