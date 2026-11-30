"""Taux de référence de la Banque centrale européenne.

La BCE publie chaque jour ouvrable un fichier XML de taux exprimés pour 1 euro. On les
convertit ici en « valeur d'une unité de devise dans la devise de base ».
"""

from __future__ import annotations

from decimal import Decimal
from importlib import resources
from xml.etree import ElementTree

import httpx

SIX_PLACES = Decimal("0.000001")


def parse_ecb(xml_bytes: bytes) -> tuple[str, dict[str, Decimal]]:
    """Retourne (date du fichier, {devise: unités de devise pour 1 EUR})."""
    root = ElementTree.fromstring(xml_bytes)
    as_of: str | None = None
    per_eur: dict[str, Decimal] = {}
    for node in root.iter():
        if not node.tag.endswith("Cube"):
            continue
        if "time" in node.attrib:
            as_of = node.attrib["time"]
        elif "currency" in node.attrib and "rate" in node.attrib:
            per_eur[node.attrib["currency"]] = Decimal(node.attrib["rate"])
    if as_of is None or not per_eur:
        raise ValueError("fichier de taux BCE illisible : ni date ni taux trouvés")
    return as_of, per_eur


def to_base(per_eur: dict[str, Decimal], base: str) -> dict[str, str]:
    """Convertit des taux « par euro » en valeur d'une unité de chaque devise en devise de base."""
    if base == "EUR":
        base_per_eur = Decimal(1)
    elif base in per_eur:
        base_per_eur = per_eur[base]
    else:
        raise ValueError(f"la devise de base {base} est absente du fichier de taux")
    result = {}
    if base != "EUR":
        result["EUR"] = format(base_per_eur.quantize(SIX_PLACES), "f")
    for currency, rate in per_eur.items():
        if currency == base or rate <= 0:
            continue
        result[currency] = format((base_per_eur / rate).quantize(SIX_PLACES), "f")
    return result


def fetch_ecb(url: str, timeout: float = 10.0) -> bytes:
    response = httpx.get(url, timeout=timeout, follow_redirects=True)
    response.raise_for_status()
    return response.content


def sample_xml() -> bytes:
    """Fichier d'exemple fourni avec le code, au format BCE. Les valeurs sont illustratives."""
    return resources.files("fxhedge").joinpath("data/ecb_sample.xml").read_bytes()
