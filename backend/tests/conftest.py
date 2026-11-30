from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from fxhedge.api import create_app
from fxhedge.db import create_all, make_engine

TODAY = date(2026, 6, 1)


@pytest.fixture
def engine():
    engine = make_engine("sqlite://")
    create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def client():
    app = create_app("sqlite://", "CAD")
    with TestClient(app) as test_client:
        yield test_client
    app.state.engine.dispose()


def csv_bytes(*rows: str) -> bytes:
    return ("reference,entity,currency,amount,value_date\n" + "\n".join(rows) + "\n").encode()
