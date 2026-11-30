"""Opérations métier. Chacune valide sa demande, écrit un événement, puis applique cet
événement à l'état, le tout dans une seule transaction : soit les deux sont écrits, soit
aucun.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from . import journal, projector
from . import rates as rates_module
from .config import SUPPORTED_CURRENCIES
from .coverage import BUCKET_NAMES
from .db import batches, exposures, hedges
from .ingest import parse_date, parse_decimal, plain, validate_exposures


class DomainError(Exception):
    def __init__(self, status: int, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.details = details


def _record(
    conn: Connection, type_: str, payload: dict[str, Any], actor: str, now: datetime | None
) -> journal.Event:
    event = journal.append(conn, type_, payload, actor, now)
    projector.apply(conn, event.type, event.payload)
    return event


def import_exposures(
    conn: Connection,
    content: bytes,
    filename: str,
    actor: str,
    base_currency: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    file_sha256 = hashlib.sha256(content).hexdigest()
    already = conn.execute(
        select(batches.c.batch_id).where(batches.c.file_sha256 == file_sha256)
    ).first()
    if already:
        raise DomainError(
            409, "ce fichier a déjà été importé", {"batch_id": already.batch_id}
        )

    existing = {row.reference for row in conn.execute(select(exposures.c.reference)).all()}
    rows, errors = validate_exposures(content, existing, base_currency)
    if errors:
        raise DomainError(422, "fichier refusé : aucune ligne n'a été importée", errors)

    batch_id = str(uuid.uuid4())
    payload = {
        "batch_id": batch_id,
        "file_sha256": file_sha256,
        "filename": filename,
        "rows": [{"id": str(uuid.uuid4()), **row} for row in rows],
    }
    event = _record(conn, "ExposuresImported", payload, actor, now)
    return {"batch_id": batch_id, "rows_imported": len(rows), "event_seq": event.seq}


def book_hedge(
    conn: Connection,
    data: dict[str, str],
    actor: str,
    base_currency: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    problems = []
    currency = data.get("currency", "").strip().upper()
    if currency not in SUPPORTED_CURRENCIES or currency == base_currency:
        problems.append({"field": "currency", "message": "devise inconnue ou égale à la base"})
    notional = parse_decimal(data.get("notional", ""))
    if notional is None or notional == 0:
        problems.append({"field": "notional", "message": "notionnel illisible ou nul"})
    forward_rate = parse_decimal(data.get("forward_rate", ""))
    if forward_rate is None or forward_rate <= 0:
        problems.append({"field": "forward_rate", "message": "le taux à terme doit être positif"})
    maturity = parse_date(data.get("maturity_date", ""))
    if maturity is None:
        problems.append({"field": "maturity_date", "message": "date attendue au format AAAA-MM-JJ"})
    counterparty = data.get("counterparty", "").strip()
    if not counterparty:
        problems.append({"field": "counterparty", "message": "contrepartie vide"})
    if problems:
        raise DomainError(422, "contrat refusé", problems)

    payload = {
        "id": str(uuid.uuid4()),
        "currency": currency,
        "notional": plain(notional),  # type: ignore[arg-type]
        "forward_rate": plain(forward_rate),  # type: ignore[arg-type]
        "maturity_date": maturity.isoformat(),  # type: ignore[union-attr]
        "counterparty": counterparty,
    }
    event = _record(conn, "HedgeBooked", payload, actor, now)
    return {"id": payload["id"], "event_seq": event.seq}


def cancel_hedge(
    conn: Connection, hedge_id: str, reason: str, actor: str, now: datetime | None = None
) -> dict[str, Any]:
    row = conn.execute(select(hedges.c.status).where(hedges.c.id == hedge_id)).first()
    if row is None:
        raise DomainError(404, "contrat introuvable")
    if row.status != "active":
        raise DomainError(409, "ce contrat est déjà annulé")
    if not reason.strip():
        raise DomainError(422, "un motif d'annulation est obligatoire")
    event = _record(
        conn, "HedgeCancelled", {"id": hedge_id, "reason": reason.strip()}, actor, now
    )
    return {"id": hedge_id, "event_seq": event.seq}


def set_policy(
    conn: Connection, buckets: list[dict[str, str]], actor: str, now: datetime | None = None
) -> dict[str, Any]:
    problems = []
    cleaned = []
    names = [b.get("bucket", "") for b in buckets]
    if len(set(names)) != len(names):
        problems.append({"field": "bucket", "message": "une tranche est définie deux fois"})
    for entry in buckets:
        name = entry.get("bucket", "")
        low = parse_decimal(entry.get("min_ratio", ""))
        high = parse_decimal(entry.get("max_ratio", ""))
        if name not in BUCKET_NAMES:
            problems.append({"field": "bucket", "message": f"tranche inconnue : {name}"})
        elif low is None or high is None or not (Decimal(0) <= low <= high <= Decimal(2)):
            problems.append(
                {"field": name, "message": "il faut 0 ≤ minimum ≤ maximum ≤ 2"}
            )
        else:
            cleaned.append({"bucket": name, "min_ratio": plain(low), "max_ratio": plain(high)})
    if not buckets:
        problems.append({"field": "buckets", "message": "la politique est vide"})
    if problems:
        raise DomainError(422, "politique refusée", problems)
    cleaned.sort(key=lambda b: BUCKET_NAMES.index(b["bucket"]))
    event = _record(conn, "PolicySet", {"buckets": cleaned}, actor, now)
    return {"buckets": cleaned, "event_seq": event.seq}


def load_rates(
    conn: Connection,
    xml_bytes: bytes,
    source: str,
    actor: str,
    base_currency: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    try:
        as_of, per_eur = rates_module.parse_ecb(xml_bytes)
        converted = rates_module.to_base(per_eur, base_currency)
    except Exception as exc:  # fichier externe : toute erreur de lecture est un refus
        raise DomainError(502, f"taux refusés : {exc}") from exc
    payload = {"as_of": as_of, "source": source, "base": base_currency, "rates": converted}
    event = _record(conn, "RatesLoaded", payload, actor, now)
    return {"as_of": as_of, "source": source, "count": len(converted), "event_seq": event.seq}
