from __future__ import annotations

from datetime import date, timedelta

import pytest

from fxhedge import coverage, rates, service
from fxhedge.coverage import DEFAULT_POLICY, bucket_for

from .conftest import TODAY, csv_bytes


def day(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def setup_book(conn, exposures: list[str], hedges: list[tuple[str, str, int]]):
    service.set_policy(conn, [dict(b) for b in DEFAULT_POLICY], "test")
    service.load_rates(conn, rates.sample_xml(), "exemple", "test", "CAD")
    service.import_exposures(conn, csv_bytes(*exposures), "t.csv", "test", "CAD")
    for currency, notional, offset in hedges:
        service.book_hedge(
            conn,
            {
                "currency": currency,
                "notional": notional,
                "forward_rate": "1.4",
                "maturity_date": day(offset),
                "counterparty": "Banque",
            },
            "test",
            "CAD",
        )


def line(result, currency, bucket):
    return next(
        row for row in result["lines"] if row["currency"] == currency and row["bucket"] == bucket
    )


@pytest.mark.parametrize(
    ("offset", "expected"),
    [(0, "0-3M"), (90, "0-3M"), (91, "3-6M"), (180, "3-6M"), (181, "6-12M"), (365, "6-12M"),
     (366, "12M+"), (-1, None)],
)
def test_bucket_boundaries(offset, expected):
    assert bucket_for(TODAY + timedelta(days=offset), TODAY) == expected


@pytest.mark.parametrize(
    ("hedged", "status"),
    [("740", "sous_couvert"), ("750", "conforme"), ("1000", "conforme"), ("1001", "sur_couvert"),
     ("-100", "sens_inverse")],
)
def test_status_against_the_zero_to_three_month_policy(engine, hedged, status):
    with engine.begin() as conn:
        setup_book(conn, [f"F1,Ventes,USD,1000,{day(30)}"], [("USD", hedged, 30)])
        result = coverage.compute(conn, TODAY)
    assert line(result, "USD", "0-3M")["status"] == status


def test_payable_hedged_by_a_forward_purchase_is_compliant(engine):
    with engine.begin() as conn:
        setup_book(conn, [f"A1,Achats,GBP,-1000,{day(30)}"], [("GBP", "-800", 30)])
        result = coverage.compute(conn, TODAY)
    row = line(result, "GBP", "0-3M")
    assert row["ratio"] == "0.8000"
    assert row["status"] == "conforme"


def test_unhedged_payable_shows_a_plain_zero_ratio(engine):
    with engine.begin() as conn:
        setup_book(conn, [f"A1,Achats,GBP,-1000,{day(30)}"], [])
        result = coverage.compute(conn, TODAY)
    assert line(result, "GBP", "0-3M")["ratio"] == "0.0000"


def test_exposures_in_one_bucket_are_netted(engine):
    with engine.begin() as conn:
        setup_book(
            conn,
            [f"F1,Ventes,USD,1000,{day(10)}", f"A1,Achats,USD,-400,{day(20)}"],
            [("USD", "480", 15)],
        )
        result = coverage.compute(conn, TODAY)
    row = line(result, "USD", "0-3M")
    assert row["exposure"] == "600"
    assert row["ratio"] == "0.8000"


def test_open_amount_is_valued_in_base_currency(engine):
    with engine.begin() as conn:
        setup_book(conn, [f"F1,Ventes,USD,1000,{day(30)}"], [("USD", "800", 30)])
        result = coverage.compute(conn, TODAY)
    row = line(result, "USD", "0-3M")
    # Fichier d'exemple : 1 EUR = 1,08 USD = 1,50 CAD, donc 1 USD = 1,388889 CAD.
    assert row["open"] == "200"
    assert row["open_in_base"] == "277.78"


def test_hedge_without_exposure_raises_an_alert(engine):
    with engine.begin() as conn:
        setup_book(conn, [f"F1,Ventes,USD,1000,{day(30)}"], [("EUR", "500", 30)])
        result = coverage.compute(conn, TODAY)
    assert line(result, "EUR", "0-3M")["status"] == "sans_exposition"
    assert "EUR" in [a["currency"] for a in result["alerts"]]


def test_cancelled_hedge_no_longer_counts(engine):
    with engine.begin() as conn:
        setup_book(conn, [f"F1,Ventes,USD,1000,{day(30)}"], [])
        booked = service.book_hedge(
            conn,
            {"currency": "USD", "notional": "900", "forward_rate": "1.4",
             "maturity_date": day(30), "counterparty": "Banque"},
            "test",
            "CAD",
        )
        assert line(coverage.compute(conn, TODAY), "USD", "0-3M")["status"] == "conforme"
        service.cancel_hedge(conn, booked["id"], "saisie en double", "test")
        result = coverage.compute(conn, TODAY)
    assert line(result, "USD", "0-3M")["status"] == "sous_couvert"


def test_matured_items_are_excluded_and_counted(engine):
    with engine.begin() as conn:
        setup_book(conn, [f"F1,Ventes,USD,1000,{day(-5)}", f"F2,Ventes,USD,1000,{day(5)}"], [])
        result = coverage.compute(conn, TODAY)
    assert result["matured_excluded"] == 1
    assert line(result, "USD", "0-3M")["exposure"] == "1000"


def test_bucket_beyond_twelve_months_has_no_policy_by_default(engine):
    with engine.begin() as conn:
        setup_book(conn, [f"F1,Ventes,USD,1000,{day(400)}"], [("USD", "100", 400)])
        result = coverage.compute(conn, TODAY)
    assert line(result, "USD", "12M+")["status"] == "sans_politique"


def test_same_book_gives_a_different_answer_on_a_later_date(engine):
    with engine.begin() as conn:
        setup_book(conn, [f"F1,Ventes,USD,1000,{day(100)}"], [("USD", "600", 100)])
        today = coverage.compute(conn, TODAY)
        later = coverage.compute(conn, date.fromisoformat(day(30)))
    assert line(today, "USD", "3-6M")["status"] == "conforme"
    assert line(later, "USD", "0-3M")["status"] == "sous_couvert"
