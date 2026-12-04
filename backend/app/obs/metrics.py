"""Prometheus metrics (plan §7.4 / Step 7.4). One dedicated registry for the process."""
from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS = Counter(
    "http_requests_total", "HTTP requests", ["method", "route", "status"], registry=REGISTRY
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
    registry=REGISTRY,
)
INGEST_ROWS = Counter("nrw_ingest_rows_total", "Ingested rows", ["kind", "result"], registry=REGISTRY)
INGEST_REJECTIONS = Counter(
    "nrw_ingest_rejections_total", "Rejected ingest rows", ["kind", "reason"], registry=REGISTRY
)
FUSION_RUNS = Counter("nrw_fusion_runs_total", "Fusion pipeline runs", ["result"], registry=REGISTRY)
FUSION_DURATION = Histogram("nrw_fusion_duration_seconds", "Fusion pipeline duration", registry=REGISTRY)
ROLE_UP = Gauge("nrw_role_up", "Intelligence role health (1 up, 0 down)", ["role"], registry=REGISTRY)
ROLE_ERRORS = Counter("nrw_role_errors_total", "Intelligence role errors", ["role"], registry=REGISTRY)
RANKER_FALLBACK = Gauge("nrw_ranker_fallback", "1 when the fallback ranker is active", registry=REGISTRY)
REVIEW_REQUIRED = Gauge("nrw_review_required_items", "Queue items flagged review_required", registry=REGISTRY)
DMA_DATA_AGE = Gauge(
    "nrw_dma_data_age_seconds", "Age of latest data per DMA and source (simulated clock)",
    ["dma_id", "source"], registry=REGISTRY,
)
CASE_TRANSITIONS = Counter(
    "nrw_case_transitions_total", "Case status transitions", ["from_status", "to_status"], registry=REGISTRY
)
SNAPSHOT_AGE = Gauge("nrw_snapshot_age_seconds", "Age of the served queue snapshot", registry=REGISTRY)
