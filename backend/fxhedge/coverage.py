"""Calcul de la couverture par devise et par échéance.

Conventions de signe :
- exposition positive = on recevra de la devise (créance) ; négative = on devra en payer.
- notionnel de couverture positif = devise vendue à terme ; négatif = devise achetée.
Une créance de 100 est donc couverte par un notionnel de +100, et le ratio vaut
notionnel / exposition.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from .db import exposures, hedges, policy, rates
from .ingest import plain

# (nom, premier jour inclus, dernier jour inclus) en jours à partir de la date d'analyse.
BUCKETS: tuple[tuple[str, int, int | None], ...] = (
    ("0-3M", 0, 90),
    ("3-6M", 91, 180),
    ("6-12M", 181, 365),
    ("12M+", 366, None),
)
BUCKET_NAMES = tuple(name for name, _, _ in BUCKETS)

DEFAULT_POLICY = (
    {"bucket": "0-3M", "min_ratio": "0.75", "max_ratio": "1.00"},
    {"bucket": "3-6M", "min_ratio": "0.50", "max_ratio": "0.80"},
    {"bucket": "6-12M", "min_ratio": "0.25", "max_ratio": "0.60"},
)


def bucket_for(target: date, as_of: date) -> str | None:
    """Retourne None pour une date passée : l'échéance est tombée, il n'y a plus rien à couvrir."""
    days = (target - as_of).days
    if days < 0:
        return None
    for name, start, end in BUCKETS:
        if days >= start and (end is None or days <= end):
            return name
    return None


def _status(exposure: Decimal, hedged: Decimal, limits: tuple[Decimal, Decimal] | None) -> str:
    if exposure == 0:
        return "sans_exposition" if hedged != 0 else "vide"
    ratio = hedged / exposure
    if ratio < 0:
        return "sens_inverse"
    if limits is None:
        return "sans_politique"
    low, high = limits
    if ratio < low:
        return "sous_couvert"
    if ratio > high:
        return "sur_couvert"
    return "conforme"


def compute(conn: Connection, as_of: date) -> dict[str, Any]:
    limits = {
        row.bucket: (Decimal(row.min_ratio), Decimal(row.max_ratio))
        for row in conn.execute(select(policy)).all()
    }
    rate_rows = conn.execute(select(rates)).all()
    fx = {row.currency: Decimal(row.base_per_unit) for row in rate_rows}
    rates_as_of = rate_rows[0].as_of if rate_rows else None

    cells: dict[tuple[str, str], dict[str, Decimal]] = {}
    matured = 0

    def cell(currency: str, bucket: str) -> dict[str, Decimal]:
        return cells.setdefault(
            (currency, bucket), {"exposure": Decimal(0), "hedged": Decimal(0)}
        )

    for row in conn.execute(select(exposures)).all():
        bucket = bucket_for(date.fromisoformat(row.value_date), as_of)
        if bucket is None:
            matured += 1
            continue
        cell(row.currency, bucket)["exposure"] += Decimal(row.amount)

    for row in conn.execute(select(hedges).where(hedges.c.status == "active")).all():
        bucket = bucket_for(date.fromisoformat(row.maturity_date), as_of)
        if bucket is None:
            matured += 1
            continue
        cell(row.currency, bucket)["hedged"] += Decimal(row.notional)

    lines = []
    for (currency, bucket), values in sorted(
        cells.items(), key=lambda item: (item[0][0], BUCKET_NAMES.index(item[0][1]))
    ):
        exposure, hedged = values["exposure"], values["hedged"]
        status = _status(exposure, hedged, limits.get(bucket))
        open_amount = exposure - hedged
        rate = fx.get(currency)
        bucket_limits = limits.get(bucket)
        lines.append(
            {
                "currency": currency,
                "bucket": bucket,
                "exposure": plain(exposure),
                "hedged": plain(hedged),
                "open": plain(open_amount),
                # abs() sur zéro : sans lui, 0 / -150000 s'écrit « -0.0000 ».
                "ratio": None
                if exposure == 0
                else f"{abs(hedged / exposure) if hedged == 0 else hedged / exposure:.4f}",
                "min_ratio": plain(bucket_limits[0]) if bucket_limits else None,
                "max_ratio": plain(bucket_limits[1]) if bucket_limits else None,
                "status": status,
                "open_in_base": None if rate is None else f"{open_amount * rate:.2f}",
            }
        )

    alerts = [
        line for line in lines if line["status"] in ("sous_couvert", "sur_couvert", "sens_inverse",
                                                     "sans_exposition")
    ]
    return {
        "as_of": as_of.isoformat(),
        "rates_as_of": rates_as_of,
        "lines": lines,
        "alerts": alerts,
        "matured_excluded": matured,
    }
