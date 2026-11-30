"""Lecture et contrôle d'un fichier d'expositions.

Un fichier est accepté en entier ou refusé en entier. Importer la moitié d'un fichier
donnerait un ratio de couverture faux sans que personne le voie ; mieux vaut un refus
avec la liste complète des lignes à corriger.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .config import MAX_IMPORT_ROWS, SUPPORTED_CURRENCIES

REQUIRED_COLUMNS = ("reference", "entity", "currency", "amount", "value_date")


def parse_decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text.strip())
    except (InvalidOperation, AttributeError):
        return None
    return value if value.is_finite() else None


def parse_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except (ValueError, AttributeError):
        return None


def plain(value: Decimal) -> str:
    """Écriture décimale sans exposant, stable d'un rejeu à l'autre."""
    return format(value, "f")


def validate_exposures(
    content: bytes, existing_references: set[str], base_currency: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Retourne (lignes valides, erreurs). Si la liste d'erreurs n'est pas vide, rien
    ne doit être importé."""
    errors: list[dict[str, Any]] = []

    def error(line: int, field: str, message: str) -> None:
        errors.append({"line": line, "field": field, "message": message})

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        error(0, "fichier", "le fichier n'est pas encodé en UTF-8")
        return [], errors

    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        error(1, "en-tête", "colonnes manquantes : " + ", ".join(missing))
        return [], errors

    rows: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for line, raw in enumerate(reader, start=2):
        if line - 1 > MAX_IMPORT_ROWS:
            error(line, "fichier", f"plus de {MAX_IMPORT_ROWS} lignes")
            break
        record = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        before = len(errors)

        reference = record["reference"]
        if not reference:
            error(line, "reference", "référence vide")
        elif reference in seen:
            error(line, "reference", f"référence déjà présente à la ligne {seen[reference]}")
        elif reference in existing_references:
            error(line, "reference", "référence déjà importée dans un lot précédent")
        else:
            seen[reference] = line

        if not record["entity"]:
            error(line, "entity", "entité vide")

        currency = record["currency"].upper()
        if currency not in SUPPORTED_CURRENCIES:
            error(line, "currency", f"devise inconnue : {record['currency'] or '(vide)'}")
        elif currency == base_currency:
            error(line, "currency", f"{base_currency} est la devise de base, pas une exposition")

        amount = parse_decimal(record["amount"])
        if amount is None:
            error(line, "amount", f"montant illisible : {record['amount'] or '(vide)'}")
        elif amount == 0:
            error(line, "amount", "montant nul")

        value_date = parse_date(record["value_date"])
        if value_date is None:
            error(line, "value_date", "date attendue au format AAAA-MM-JJ")

        if len(errors) == before:
            rows.append(
                {
                    "reference": reference,
                    "entity": record["entity"],
                    "currency": currency,
                    "amount": plain(amount),  # type: ignore[arg-type]
                    "value_date": value_date.isoformat(),  # type: ignore[union-attr]
                }
            )

    if not rows and not errors:
        error(2, "fichier", "le fichier ne contient aucune ligne")
    return rows, errors
