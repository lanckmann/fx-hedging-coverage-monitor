from __future__ import annotations

from decimal import Decimal

import pytest

from fxhedge import rates


def test_sample_file_parses():
    as_of, per_eur = rates.parse_ecb(rates.sample_xml())
    assert as_of == "2026-01-02"
    assert per_eur["USD"] == Decimal("1.0800")
    assert per_eur["CAD"] == Decimal("1.5000")


def test_conversion_to_a_non_euro_base():
    _, per_eur = rates.parse_ecb(rates.sample_xml())
    converted = rates.to_base(per_eur, "CAD")
    assert converted["EUR"] == "1.500000"
    assert converted["USD"] == "1.388889"
    assert converted["GBP"] == "1.764706"
    assert "CAD" not in converted


def test_conversion_to_euro_base():
    converted = rates.to_base({"USD": Decimal("1.25")}, "EUR")
    assert converted == {"USD": "0.800000"}


def test_base_missing_from_the_file_is_an_error():
    with pytest.raises(ValueError, match="NOK"):
        rates.to_base({"USD": Decimal("1.08")}, "NOK")


def test_file_without_rates_is_an_error():
    with pytest.raises(ValueError):
        rates.parse_ecb(b"<Envelope><Cube/></Envelope>")
