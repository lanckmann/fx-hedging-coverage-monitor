from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Header, Query, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import select, text

from . import config, coverage, journal, projector, service
from . import rates as rates_module
from .db import create_all, exposures, hedges, make_engine, policy, rates

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


class HedgeIn(BaseModel):
    currency: str
    notional: str
    forward_rate: str
    maturity_date: str
    counterparty: str


class CancelIn(BaseModel):
    reason: str


class PolicyBucket(BaseModel):
    bucket: str
    min_ratio: str
    max_ratio: str


class PolicyIn(BaseModel):
    buckets: list[PolicyBucket]


def create_app(database_url: str | None = None, base_currency: str | None = None) -> FastAPI:
    engine = make_engine(database_url or config.DATABASE_URL)
    create_all(engine)
    base = base_currency or config.BASE_CURRENCY

    app = FastAPI(title="fxhedge", version="0.1.0")
    app.state.engine = engine

    @app.exception_handler(service.DomainError)
    async def domain_error(_request: Any, exc: service.DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status, content={"message": exc.message, "details": exc.details}
        )

    def actor_of(header_value: str | None) -> str:
        return (header_value or "").strip()[:80] or "inconnu"

    @app.get("/health")
    def health() -> dict[str, Any]:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "base_currency": base}

    # --- Expositions -------------------------------------------------------------

    @app.post("/api/exposures/import", status_code=201)
    async def import_exposures(
        file: UploadFile, x_actor: str | None = Header(default=None)
    ) -> dict[str, Any]:
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise service.DomainError(413, "fichier de plus de 5 Mo")
        with engine.begin() as conn:
            return service.import_exposures(
                conn, content, file.filename or "sans-nom.csv", actor_of(x_actor), base
            )

    @app.get("/api/exposures")
    def list_exposures() -> list[dict[str, Any]]:
        with engine.connect() as conn:
            rows = conn.execute(
                select(exposures).order_by(exposures.c.value_date, exposures.c.reference)
            )
            return [dict(r) for r in rows.mappings().all()]

    # --- Couvertures -------------------------------------------------------------

    @app.post("/api/hedges", status_code=201)
    def book_hedge(body: HedgeIn, x_actor: str | None = Header(default=None)) -> dict[str, Any]:
        with engine.begin() as conn:
            return service.book_hedge(conn, body.model_dump(), actor_of(x_actor), base)

    @app.post("/api/hedges/{hedge_id}/cancel")
    def cancel_hedge(
        hedge_id: str, body: CancelIn, x_actor: str | None = Header(default=None)
    ) -> dict[str, Any]:
        with engine.begin() as conn:
            return service.cancel_hedge(conn, hedge_id, body.reason, actor_of(x_actor))

    @app.get("/api/hedges")
    def list_hedges() -> list[dict[str, Any]]:
        with engine.connect() as conn:
            rows = conn.execute(select(hedges).order_by(hedges.c.maturity_date, hedges.c.id))
            return [dict(r) for r in rows.mappings().all()]

    # --- Politique ---------------------------------------------------------------

    @app.get("/api/policy")
    def get_policy() -> list[dict[str, Any]]:
        with engine.connect() as conn:
            rows = [dict(r) for r in conn.execute(select(policy)).mappings().all()]
        rows.sort(key=lambda r: coverage.BUCKET_NAMES.index(r["bucket"]))
        return rows

    @app.put("/api/policy")
    def put_policy(body: PolicyIn, x_actor: str | None = Header(default=None)) -> dict[str, Any]:
        with engine.begin() as conn:
            return service.set_policy(
                conn, [b.model_dump() for b in body.buckets], actor_of(x_actor)
            )

    # --- Taux --------------------------------------------------------------------

    @app.get("/api/rates")
    def list_rates() -> list[dict[str, Any]]:
        with engine.connect() as conn:
            rows = conn.execute(select(rates).order_by(rates.c.currency))
            return [dict(r) for r in rows.mappings().all()]

    @app.post("/api/rates/refresh")
    def refresh_rates(
        source: str = Query(default="bce", pattern="^(bce|exemple)$"),
        x_actor: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if source == "exemple":
            xml_bytes, label = rates_module.sample_xml(), "exemple illustratif"
        else:
            try:
                xml_bytes, label = rates_module.fetch_ecb(config.ECB_URL), "BCE"
            except httpx.HTTPError as exc:
                raise service.DomainError(502, f"la BCE n'a pas répondu : {exc}") from exc
        with engine.begin() as conn:
            return service.load_rates(conn, xml_bytes, label, actor_of(x_actor), base)

    # --- Couverture --------------------------------------------------------------

    @app.get("/api/coverage")
    def get_coverage(as_of: date | None = None) -> dict[str, Any]:
        with engine.connect() as conn:
            result = coverage.compute(conn, as_of or date.today())
        result["base_currency"] = base
        return result

    # --- Journal -----------------------------------------------------------------

    @app.get("/api/audit")
    def audit(
        limit: int = Query(default=50, ge=1, le=500), before_seq: int | None = None
    ) -> list[dict[str, Any]]:
        with engine.connect() as conn:
            page = journal.read_page(conn, limit, before_seq)
        return [
            {
                "seq": e.seq,
                "type": e.type,
                "actor": e.actor,
                "recorded_at": e.recorded_at,
                "hash": e.hash,
                "summary": _summary(e),
            }
            for e in page
        ]

    @app.get("/api/audit/verify")
    def audit_verify() -> dict[str, Any]:
        with engine.connect() as conn:
            return journal.verify_chain(conn)

    @app.post("/api/audit/replay")
    def audit_replay() -> dict[str, Any]:
        with engine.connect() as conn:
            return projector.replay_check(conn)

    static_dir = Path(os.environ.get("FXHEDGE_STATIC_DIR", ""))
    if os.environ.get("FXHEDGE_STATIC_DIR") and static_dir.is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="interface")

    return app


def _summary(event: journal.Event) -> str:
    p = event.payload
    if event.type == "ExposuresImported":
        return f"{len(p['rows'])} expositions importées depuis {p['filename']}"
    if event.type == "HedgeBooked":
        return f"contrat à terme {p['currency']} {p['notional']} échéance {p['maturity_date']}"
    if event.type == "HedgeCancelled":
        return f"contrat annulé : {p['reason']}"
    if event.type == "PolicySet":
        return "politique : " + ", ".join(
            f"{b['bucket']} {b['min_ratio']}–{b['max_ratio']}" for b in p["buckets"]
        )
    if event.type == "RatesLoaded":
        return f"{len(p['rates'])} taux du {p['as_of']} ({p['source']})"
    return event.type


def app_factory() -> FastAPI:
    """Point d'entrée pour `uvicorn fxhedge.api:app_factory --factory`."""
    return create_app()
