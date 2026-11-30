"""Schéma. Deux familles de tables, volontairement séparées :

- `events` est le journal. On n'y fait que des insertions.
- les tables d'état (`exposures`, `hedges`, `policy`, `rates`) sont dérivées du journal
  par le projecteur. On peut les effacer et les reconstruire à tout moment.

Les montants sont stockés en texte décimal : SQLite n'a pas de type décimal exact et un
flottant fausserait les ratios de couverture.
"""

from __future__ import annotations

from sqlalchemy import Column, Integer, MetaData, String, Table, Text, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

journal_meta = MetaData()

events = Table(
    "events",
    journal_meta,
    # La clé primaire sur `seq` empêche deux écrivains d'ajouter le même numéro :
    # le second échoue au lieu de créer une bifurcation dans la chaîne.
    Column("seq", Integer, primary_key=True, autoincrement=False),
    Column("type", String(40), nullable=False),
    Column("payload", Text, nullable=False),
    Column("actor", String(80), nullable=False),
    Column("recorded_at", String(40), nullable=False),
    Column("prev_hash", String(64), nullable=False),
    Column("hash", String(64), nullable=False),
)

state_meta = MetaData()

exposures = Table(
    "exposures",
    state_meta,
    Column("id", String(36), primary_key=True),
    Column("batch_id", String(36), nullable=False),
    Column("reference", String(80), nullable=False, unique=True),
    Column("entity", String(80), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("amount", String(40), nullable=False),
    Column("value_date", String(10), nullable=False),
)

batches = Table(
    "batches",
    state_meta,
    Column("batch_id", String(36), primary_key=True),
    Column("file_sha256", String(64), nullable=False, unique=True),
    Column("filename", String(200), nullable=False),
    Column("row_count", Integer, nullable=False),
)

hedges = Table(
    "hedges",
    state_meta,
    Column("id", String(36), primary_key=True),
    Column("currency", String(3), nullable=False),
    Column("notional", String(40), nullable=False),
    Column("forward_rate", String(40), nullable=False),
    Column("maturity_date", String(10), nullable=False),
    Column("counterparty", String(80), nullable=False),
    Column("status", String(12), nullable=False),
)

policy = Table(
    "policy",
    state_meta,
    Column("bucket", String(8), primary_key=True),
    Column("min_ratio", String(12), nullable=False),
    Column("max_ratio", String(12), nullable=False),
)

rates = Table(
    "rates",
    state_meta,
    Column("currency", String(3), primary_key=True),
    Column("base_per_unit", String(40), nullable=False),
    Column("as_of", String(10), nullable=False),
    Column("source", String(40), nullable=False),
)

STATE_TABLES = (exposures, batches, hedges, policy, rates)


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in url or url == "sqlite://":
            kwargs["poolclass"] = StaticPool
        return create_engine(url, **kwargs)
    return create_engine(url)


def create_all(engine: Engine) -> None:
    journal_meta.create_all(engine)
    state_meta.create_all(engine)
