from __future__ import annotations

import os

DATABASE_URL = os.environ.get("FXHEDGE_DATABASE_URL", "sqlite:///./fxhedge.db")
BASE_CURRENCY = os.environ.get("FXHEDGE_BASE_CURRENCY", "CAD")
ECB_URL = os.environ.get(
    "FXHEDGE_ECB_URL", "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
)
MAX_IMPORT_ROWS = 10_000

# Devises publiées par la BCE dans son fichier de taux de référence, plus l'euro.
SUPPORTED_CURRENCIES = frozenset(
    "EUR USD JPY BGN CZK DKK GBP HUF PLN RON SEK CHF ISK NOK TRY AUD BRL CAD CNY HKD "
    "IDR ILS INR KRW MXN MYR NZD PHP SGD THB ZAR".split()
)
