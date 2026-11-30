from __future__ import annotations

import pytest

from fxhedge.ingest import validate_exposures

from .conftest import csv_bytes


def check(content: bytes, existing: set[str] | None = None):
    return validate_exposures(content, existing or set(), "CAD")


def test_valid_file_is_accepted():
    rows, errors = check(
        csv_bytes("F1,Ventes,usd,1000.50,2026-09-01", "F2,Achats,EUR,-250,2026-10-15")
    )
    assert errors == []
    assert rows == [
        {
            "reference": "F1",
            "entity": "Ventes",
            "currency": "USD",
            "amount": "1000.50",
            "value_date": "2026-09-01",
        },
        {
            "reference": "F2",
            "entity": "Achats",
            "currency": "EUR",
            "amount": "-250",
            "value_date": "2026-10-15",
        },
    ]


def test_file_with_excel_byte_order_mark_is_accepted():
    rows, errors = check(b"\xef\xbb\xbf" + csv_bytes("F1,Ventes,USD,10,2026-09-01"))
    assert errors == []
    assert len(rows) == 1


@pytest.mark.parametrize(
    ("row", "field"),
    [
        (",Ventes,USD,10,2026-09-01", "reference"),
        ("F1,,USD,10,2026-09-01", "entity"),
        ("F1,Ventes,XXX,10,2026-09-01", "currency"),
        ("F1,Ventes,CAD,10,2026-09-01", "currency"),
        ("F1,Ventes,USD,dix,2026-09-01", "amount"),
        ("F1,Ventes,USD,0,2026-09-01", "amount"),
        ("F1,Ventes,USD,NaN,2026-09-01", "amount"),
        ("F1,Ventes,USD,10,01/09/2026", "value_date"),
        ("F1,Ventes,USD,10,2026-02-30", "value_date"),
    ],
)
def test_each_integrity_rule_rejects_its_bad_row(row, field):
    rows, errors = check(csv_bytes(row))
    assert rows == []
    assert [e["field"] for e in errors] == [field]
    assert errors[0]["line"] == 2


def test_duplicate_reference_inside_the_file_names_the_first_line():
    _, errors = check(csv_bytes("F1,Ventes,USD,10,2026-09-01", "F1,Ventes,USD,20,2026-09-02"))
    assert len(errors) == 1
    assert errors[0]["line"] == 3
    assert "ligne 2" in errors[0]["message"]


def test_reference_from_an_earlier_batch_is_rejected():
    _, errors = check(csv_bytes("F1,Ventes,USD,10,2026-09-01"), existing={"F1"})
    assert [e["field"] for e in errors] == ["reference"]


def test_missing_column_is_reported_once_without_reading_rows():
    _, errors = check(b"reference,entity,currency,amount\nF1,Ventes,USD,10\n")
    assert len(errors) == 1
    assert "value_date" in errors[0]["message"]


def test_empty_file_is_rejected():
    _, errors = check(csv_bytes())
    assert len(errors) == 1


def test_every_bad_row_is_listed_not_just_the_first():
    _, errors = check(
        csv_bytes(
            "F1,Ventes,USD,dix,2026-09-01",
            "F2,Ventes,USD,10,2026-09-01",
            "F3,Ventes,ZZZ,10,pas-une-date",
        )
    )
    assert [(e["line"], e["field"]) for e in errors] == [
        (2, "amount"),
        (4, "currency"),
        (4, "value_date"),
    ]


def test_non_utf8_file_is_rejected():
    _, errors = check("reference,entity\nF1,Vêtements".encode("latin-1"))
    assert errors[0]["field"] == "fichier"
