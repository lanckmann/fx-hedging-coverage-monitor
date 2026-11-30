"""Commandes d'exploitation : `python -m fxhedge.cli <commande>`.

  seed     charge un jeu de démonstration daté à partir d'aujourd'hui
  verify   vérifie la chaîne de hachage du journal
  replay   rejoue le journal et compare le résultat à l'état en service
  rebuild  efface l'état et le reconstruit depuis le journal
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

from sqlalchemy import func, select

from . import config, journal, projector, service
from . import rates as rates_module
from .coverage import DEFAULT_POLICY
from .db import create_all, events, make_engine

ACTOR = "demo"

# (référence, entité, devise, montant, jours avant l'échéance)
SAMPLE_EXPOSURES = (
    ("FAC-1001", "Ventes États-Unis", "USD", "400000", 30),
    ("FAC-1002", "Ventes États-Unis", "USD", "600000", 75),
    ("FAC-1003", "Ventes États-Unis", "USD", "500000", 150),
    ("FAC-1004", "Ventes États-Unis", "USD", "800000", 270),
    ("FAC-2001", "Ventes Europe", "EUR", "300000", 45),
    ("FAC-2002", "Ventes Europe", "EUR", "450000", 120),
    ("FAC-2003", "Ventes Europe", "EUR", "250000", 300),
    ("ACH-3001", "Achats Royaume-Uni", "GBP", "-200000", 60),
    ("ACH-3002", "Achats Royaume-Uni", "GBP", "-150000", 200),
    ("ACH-4001", "Achats Japon", "JPY", "-30000000", 80),
)

# (devise, notionnel, taux à terme, jours avant l'échéance, contrepartie)
# Choisis pour produire un cas de chaque statut : conforme, sous-couvert, sur-couvert.
SAMPLE_HEDGES = (
    ("USD", "850000", "1.3850", 60, "Banque A"),
    ("USD", "150000", "1.3790", 150, "Banque A"),
    ("USD", "300000", "1.3720", 270, "Banque B"),
    ("EUR", "350000", "1.5100", 45, "Banque B"),
    ("EUR", "300000", "1.5040", 120, "Banque A"),
    ("GBP", "-170000", "1.7600", 60, "Banque B"),
    ("JPY", "-24000000", "0.0093", 80, "Banque A"),
)


def sample_csv(today: date) -> bytes:
    lines = ["reference,entity,currency,amount,value_date"]
    for reference, entity, currency, amount, days in SAMPLE_EXPOSURES:
        lines.append(f"{reference},{entity},{currency},{amount},{today + timedelta(days=days)}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def seed(engine, today: date) -> None:
    with engine.begin() as conn:
        if conn.execute(select(func.count()).select_from(events)).scalar_one():
            print("Le journal n'est pas vide : rien n'a été chargé.")
            return
        base = config.BASE_CURRENCY
        service.set_policy(conn, [dict(b) for b in DEFAULT_POLICY], ACTOR)
        service.load_rates(conn, rates_module.sample_xml(), "exemple illustratif", ACTOR, base)
        service.import_exposures(conn, sample_csv(today), "demo-expositions.csv", ACTOR, base)
        for currency, notional, rate, days, counterparty in SAMPLE_HEDGES:
            service.book_hedge(
                conn,
                {
                    "currency": currency,
                    "notional": notional,
                    "forward_rate": rate,
                    "maturity_date": (today + timedelta(days=days)).isoformat(),
                    "counterparty": counterparty,
                },
                ACTOR,
                base,
            )
    print("Jeu de démonstration chargé.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fxhedge")
    parser.add_argument("command", choices=("seed", "verify", "replay", "rebuild"))
    args = parser.parse_args(argv)

    engine = make_engine(config.DATABASE_URL)
    create_all(engine)

    if args.command == "seed":
        seed(engine, date.today())
        return 0
    if args.command == "verify":
        with engine.connect() as conn:
            result = journal.verify_chain(conn)
        if result["ok"]:
            print(f"Chaîne intacte : {result['count']} événements.")
            return 0
        print(f"Chaîne rompue à l'événement {result['first_bad_seq']} : {result['reason']}")
        return 1
    if args.command == "replay":
        with engine.connect() as conn:
            result = projector.replay_check(conn)
        if result["ok"]:
            print(f"Rejeu conforme : {result['events_replayed']} événements, même état.")
            return 0
        print("Écart : l'état en service ne correspond pas au rejeu du journal.")
        print(f"  en service : {result['live_digest']}")
        print(f"  rejoué     : {result['replayed_digest']}")
        return 1
    with engine.begin() as conn:
        count = projector.rebuild(conn)
    print(f"État reconstruit à partir de {count} événements.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
