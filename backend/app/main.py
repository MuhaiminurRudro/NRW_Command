"""FastAPI application factory."""
from __future__ import annotations

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from app import db, dbguard, resilience
from app.api import cases, citizen, dma, health, ingest, queue, recompute, roles, scenarios, simulate, system
from app.config import get_settings
from app.ingest.seed import seed_if_empty
from app.fusion.recompute import cancel_breaker_trial, trigger_recompute
from app.ml.store import get_models
from app.state import GLOBAL_INGEST_STATUS, set_value
from app.obs.logging import configure_logging, get_logger
from app.obs.metrics import HTTP_LATENCY, HTTP_REQUESTS
from app.obs.routes import route_template
from app.versions import APP_VERSION, POLICY_VERSION

_QUIET_PATHS = {"/metrics", "/healthz", "/readyz"}


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    log = get_logger("api")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        engine = db.init_engine(settings.db_path)
        db.init_db()
        dbguard.install(engine, settings.db_path.with_name("last_snapshot.json"))
        resilience.configure(settings.breaker_threshold, settings.breaker_cooldown_s)
        schema_count = len(list((settings.data_dir / "schemas").glob("*.schema.json")))
        log.info(
            "startup",
            version=APP_VERSION,
            policy_version=POLICY_VERSION,
            data_dir=str(settings.data_dir),
            schemas_found=schema_count,
            db_path=str(settings.db_path),
            seed_on_start=settings.seed_on_start,
            faults=sorted(settings.fault_set),
            admin_protected=settings.admin_enabled,
        )
        if settings.seed_on_start:
            try:
                summary = seed_if_empty(settings.data_dir)
                log.info("seed_on_start", seeded=summary is not None)
            except Exception as exc:  # noqa: BLE001 - keep serving; the UI shows ingest "down"
                log.error("seed_on_start_failed", error=str(exc))
                with db.new_session() as session:
                    set_value(session, GLOBAL_INGEST_STATUS, "down")
            try:  # train or load the small CPU models now, so the first request is fast
                with db.new_session() as session:
                    get_models(session)
            except Exception as exc:  # noqa: BLE001 - roles fall back to rule-only scoring
                log.error("models_warmup_failed", error=repr(exc))
            trigger_recompute("startup")  # fresh snapshot for the current clock and FAULTS
        if "db" in settings.fault_set:  # after startup, so there is a snapshot to serve read-only
            dbguard.set_injected(True)
        yield
        cancel_breaker_trial()
        log.info("shutdown")

    app = FastAPI(title="NRW Leak Prioritization Command Platform", version=APP_VERSION, lifespan=lifespan)

    # Registered first, so it runs inside `observe` (which then measures and logs the read-only answers too).
    app.middleware("http")(dbguard.guard)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Policy-Version"] = POLICY_VERSION
            response.headers["X-App-Version"] = APP_VERSION
            return response
        finally:
            elapsed = time.perf_counter() - start
            route_path = route_template(request)
            HTTP_LATENCY.labels(request.method, route_path).observe(elapsed)
            HTTP_REQUESTS.labels(request.method, route_path, str(status)).inc()
            if request.url.path not in _QUIET_PATHS:
                log.info(
                    "http_request",
                    method=request.method,
                    route=route_path,
                    status=status,
                    duration_ms=round(elapsed * 1000, 2),
                )

    app.include_router(health.router)
    app.include_router(system.router)
    app.include_router(queue.router)
    app.include_router(ingest.router)
    app.include_router(scenarios.router)
    app.include_router(roles.router)
    app.include_router(recompute.router)
    app.include_router(cases.router)
    app.include_router(dma.router)
    app.include_router(simulate.router)
    app.include_router(citizen.router)
    return app


app = create_app()
