from __future__ import annotations

from datetime import date, timedelta

from .conftest import csv_bytes

SOON = (date.today() + timedelta(days=30)).isoformat()
HEDGE = {
    "currency": "USD",
    "notional": "800",
    "forward_rate": "1.38",
    "maturity_date": SOON,
    "counterparty": "Banque A",
}


def upload(client, content: bytes, name: str = "expositions.csv", actor: str = "alice"):
    return client.post(
        "/api/exposures/import",
        files={"file": (name, content, "text/csv")},
        headers={"X-Actor": actor},
    )


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "base_currency": "CAD"}


def test_full_flow_from_import_to_audit(client):
    client.put(
        "/api/policy",
        json={"buckets": [{"bucket": "0-3M", "min_ratio": "0.75", "max_ratio": "1"}]},
        headers={"X-Actor": "alice"},
    )
    assert client.post("/api/rates/refresh?source=exemple").status_code == 200
    imported = upload(client, csv_bytes(f"F1,Ventes,USD,1000,{SOON}"))
    assert imported.status_code == 201
    assert imported.json()["rows_imported"] == 1
    assert client.post("/api/hedges", json=HEDGE, headers={"X-Actor": "bob"}).status_code == 201

    coverage = client.get("/api/coverage").json()
    assert coverage["base_currency"] == "CAD"
    assert [(r["currency"], r["bucket"], r["status"]) for r in coverage["lines"]] == [
        ("USD", "0-3M", "conforme")
    ]
    assert coverage["alerts"] == []

    audit = client.get("/api/audit").json()
    assert [(e["seq"], e["type"], e["actor"]) for e in audit] == [
        (4, "HedgeBooked", "bob"),
        (3, "ExposuresImported", "alice"),
        (2, "RatesLoaded", "inconnu"),
        (1, "PolicySet", "alice"),
    ]
    assert client.get("/api/audit/verify").json()["ok"] is True
    assert client.post("/api/audit/replay").json()["ok"] is True


def test_rejected_file_imports_nothing_and_writes_no_event(client):
    response = upload(client, csv_bytes(f"F1,Ventes,USD,1000,{SOON}", f"F2,Ventes,USD,abc,{SOON}"))
    assert response.status_code == 422
    assert response.json()["details"] == [
        {"line": 3, "field": "amount", "message": "montant illisible : abc"}
    ]
    assert client.get("/api/exposures").json() == []
    assert client.get("/api/audit").json() == []


def test_same_file_twice_is_refused_with_the_first_batch_id(client):
    content = csv_bytes(f"F1,Ventes,USD,1000,{SOON}")
    first = upload(client, content).json()
    second = upload(client, content, name="autre-nom.csv")
    assert second.status_code == 409
    assert second.json()["details"] == {"batch_id": first["batch_id"]}
    assert len(client.get("/api/exposures").json()) == 1


def test_invalid_hedge_lists_every_bad_field(client):
    response = client.post(
        "/api/hedges",
        json={"currency": "CAD", "notional": "0", "forward_rate": "-1",
              "maturity_date": "demain", "counterparty": " "},
    )
    assert response.status_code == 422
    assert sorted(d["field"] for d in response.json()["details"]) == [
        "counterparty", "currency", "forward_rate", "maturity_date", "notional",
    ]


def test_cancel_requires_a_reason_and_works_once(client):
    hedge_id = client.post("/api/hedges", json=HEDGE).json()["id"]
    url = f"/api/hedges/{hedge_id}/cancel"
    assert client.post(url, json={"reason": "  "}).status_code == 422
    assert client.post(url, json={"reason": "doublon"}).status_code == 200
    assert client.post(url, json={"reason": "doublon"}).status_code == 409
    assert client.get("/api/hedges").json()[0]["status"] == "cancelled"
    assert client.post("/api/hedges/inconnu/cancel", json={"reason": "x"}).status_code == 404


def test_policy_with_minimum_above_maximum_is_refused(client):
    response = client.put(
        "/api/policy",
        json={"buckets": [{"bucket": "0-3M", "min_ratio": "0.9", "max_ratio": "0.5"}]},
    )
    assert response.status_code == 422
    assert client.get("/api/policy").json() == []


def test_coverage_accepts_an_analysis_date(client):
    upload(client, csv_bytes("F1,Ventes,USD,1000,2027-03-01"))
    early = client.get("/api/coverage?as_of=2026-06-01").json()
    late = client.get("/api/coverage?as_of=2027-01-15").json()
    assert early["lines"][0]["bucket"] == "6-12M"
    assert late["lines"][0]["bucket"] == "0-3M"


def test_audit_pages_backwards(client):
    for _ in range(3):
        client.post("/api/hedges", json=HEDGE)
    newest = client.get("/api/audit?limit=2").json()
    older = client.get(f"/api/audit?limit=2&before_seq={newest[-1]['seq']}").json()
    assert [e["seq"] for e in newest] == [3, 2]
    assert [e["seq"] for e in older] == [1]
