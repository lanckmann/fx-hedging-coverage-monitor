"""Dérive l'état à partir du journal, et vérifie cette dérivation par rejeu.

`apply` est la seule fonction qui écrit dans les tables d'état. Comme elle ne lit que le
contenu de l'événement (jamais l'horloge, jamais un identifiant généré sur place), rejouer
le même journal donne toujours le même état.
"""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from . import journal
from .db import STATE_TABLES, batches, exposures, hedges, make_engine, policy, rates, state_meta


def apply(conn: Connection, type_: str, payload: dict[str, Any]) -> None:
    if type_ == "ExposuresImported":
        conn.execute(
            batches.insert().values(
                batch_id=payload["batch_id"],
                file_sha256=payload["file_sha256"],
                filename=payload["filename"],
                row_count=len(payload["rows"]),
            )
        )
        if payload["rows"]:
            conn.execute(
                exposures.insert(),
                [{**row, "batch_id": payload["batch_id"]} for row in payload["rows"]],
            )
    elif type_ == "HedgeBooked":
        conn.execute(hedges.insert().values(**payload, status="active"))
    elif type_ == "HedgeCancelled":
        conn.execute(
            hedges.update().where(hedges.c.id == payload["id"]).values(status="cancelled")
        )
    elif type_ == "PolicySet":
        conn.execute(policy.delete())
        conn.execute(policy.insert(), payload["buckets"])
    elif type_ == "RatesLoaded":
        conn.execute(rates.delete())
        conn.execute(
            rates.insert(),
            [
                {
                    "currency": currency,
                    "base_per_unit": value,
                    "as_of": payload["as_of"],
                    "source": payload["source"],
                }
                for currency, value in sorted(payload["rates"].items())
            ],
        )
    else:
        raise ValueError(f"type d'événement inconnu : {type_}")


def rebuild(conn: Connection) -> int:
    """Efface l'état et le reconstruit depuis le journal. Retourne le nombre d'événements."""
    for table in reversed(STATE_TABLES):
        conn.execute(table.delete())
    all_events = journal.read_all(conn)
    for event in all_events:
        apply(conn, event.type, event.payload)
    return len(all_events)


def state_digest(conn: Connection) -> str:
    """Empreinte de tout l'état, indépendante de l'ordre physique des lignes."""
    snapshot = {}
    for table in STATE_TABLES:
        key = list(table.primary_key.columns)[0]
        rows = conn.execute(select(table).order_by(key)).mappings().all()
        snapshot[table.name] = [dict(r) for r in rows]
    return hashlib.sha256(journal.canonical_json(snapshot).encode("utf-8")).hexdigest()


def replay_check(conn: Connection) -> dict[str, Any]:
    """Rejoue le journal dans une base vide en mémoire et compare à l'état en service.

    Un écart veut dire que les tables d'état ont été modifiées sans passer par le journal,
    ou que le projecteur a changé de comportement depuis que l'état a été écrit.
    """
    all_events = journal.read_all(conn)
    scratch = make_engine("sqlite://")
    state_meta.create_all(scratch)
    with scratch.begin() as scratch_conn:
        for event in all_events:
            apply(scratch_conn, event.type, event.payload)
        replayed = state_digest(scratch_conn)
    scratch.dispose()
    live = state_digest(conn)
    return {
        "ok": replayed == live,
        "events_replayed": len(all_events),
        "live_digest": live,
        "replayed_digest": replayed,
    }
