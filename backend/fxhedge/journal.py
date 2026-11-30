"""Journal d'audit en ajout seul, chaîné par hachage.

Chaque événement contient le hachage du précédent. Modifier, retirer ou réordonner une
ligne déjà écrite casse la chaîne à partir de cette ligne, et `verify_chain` dit où.

Ce que la chaîne ne protège pas : quelqu'un qui a un accès en écriture à la base peut
réécrire toute la chaîne depuis le début. Pour s'en prémunir il faut ancrer le dernier
hachage ailleurs (voir le README, section Limites).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from .db import events

GENESIS_HASH = "0" * 64


@dataclass(frozen=True)
class Event:
    seq: int
    type: str
    payload: dict[str, Any]
    actor: str
    recorded_at: str
    prev_hash: str
    hash: str


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(
    prev_hash: str, seq: int, type_: str, actor: str, recorded_at: str, payload_text: str
) -> str:
    material = "\n".join([prev_hash, str(seq), type_, actor, recorded_at, payload_text])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _row_to_event(row: Any) -> Event:
    return Event(
        seq=row.seq,
        type=row.type,
        payload=json.loads(row.payload),
        actor=row.actor,
        recorded_at=row.recorded_at,
        prev_hash=row.prev_hash,
        hash=row.hash,
    )


def append(
    conn: Connection,
    type_: str,
    payload: dict[str, Any],
    actor: str,
    now: datetime | None = None,
) -> Event:
    last = conn.execute(
        select(events.c.seq, events.c.hash).order_by(events.c.seq.desc()).limit(1)
    ).first()
    seq = (last.seq + 1) if last else 1
    prev_hash = last.hash if last else GENESIS_HASH
    recorded_at = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    payload_text = canonical_json(payload)
    digest = compute_hash(prev_hash, seq, type_, actor, recorded_at, payload_text)
    conn.execute(
        events.insert().values(
            seq=seq,
            type=type_,
            payload=payload_text,
            actor=actor,
            recorded_at=recorded_at,
            prev_hash=prev_hash,
            hash=digest,
        )
    )
    return Event(seq, type_, payload, actor, recorded_at, prev_hash, digest)


def read_all(conn: Connection) -> list[Event]:
    rows = conn.execute(select(events).order_by(events.c.seq)).all()
    return [_row_to_event(r) for r in rows]


def read_page(conn: Connection, limit: int, before_seq: int | None) -> list[Event]:
    query = select(events).order_by(events.c.seq.desc()).limit(limit)
    if before_seq is not None:
        query = query.where(events.c.seq < before_seq)
    return [_row_to_event(r) for r in conn.execute(query).all()]


def verify_chain(conn: Connection) -> dict[str, Any]:
    """Relit tout le journal et recalcule chaque hachage."""
    rows = conn.execute(select(events).order_by(events.c.seq)).all()
    expected_prev = GENESIS_HASH
    for position, row in enumerate(rows, start=1):
        if row.seq != position:
            return _broken(len(rows), position, f"numéro attendu {position}, trouvé {row.seq}")
        if row.prev_hash != expected_prev:
            return _broken(len(rows), row.seq, "le hachage précédent ne correspond pas")
        recomputed = compute_hash(
            row.prev_hash, row.seq, row.type, row.actor, row.recorded_at, row.payload
        )
        if recomputed != row.hash:
            return _broken(len(rows), row.seq, "le contenu ne correspond plus à son hachage")
        expected_prev = row.hash
    return {"ok": True, "count": len(rows), "head_hash": expected_prev}


def _broken(count: int, seq: int, reason: str) -> dict[str, Any]:
    return {"ok": False, "count": count, "first_bad_seq": seq, "reason": reason}
