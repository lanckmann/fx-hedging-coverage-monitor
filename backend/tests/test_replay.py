"""Essais de rejeu : l'état doit pouvoir être reconstruit à l'identique depuis le journal."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select

from fxhedge import cli, coverage, projector
from fxhedge.db import exposures, hedges

from .conftest import TODAY


def seeded(engine):
    cli.seed(engine, TODAY)
    return engine


def test_replaying_the_journal_gives_the_live_state(engine):
    seeded(engine)
    with engine.connect() as conn:
        result = projector.replay_check(conn)
    assert result["ok"] is True
    assert result["events_replayed"] == 10
    assert result["live_digest"] == result["replayed_digest"]


def test_replay_still_matches_after_a_cancellation(engine):
    from fxhedge import service

    seeded(engine)
    with engine.begin() as conn:
        hedge_id = conn.execute(select(hedges.c.id).limit(1)).scalar_one()
        service.cancel_hedge(conn, hedge_id, "erreur de contrepartie", "test")
        assert projector.replay_check(conn)["ok"] is True


def test_state_changed_behind_the_journal_is_caught(engine):
    seeded(engine)
    with engine.begin() as conn:
        conn.execute(
            exposures.update().where(exposures.c.reference == "FAC-1001").values(amount="1")
        )
        result = projector.replay_check(conn)
    assert result["ok"] is False
    assert result["live_digest"] != result["replayed_digest"]


def test_row_deleted_behind_the_journal_is_caught(engine):
    seeded(engine)
    with engine.begin() as conn:
        conn.execute(hedges.delete().where(hedges.c.currency == "JPY"))
        assert projector.replay_check(conn)["ok"] is False


def test_rebuild_repairs_a_damaged_state(engine):
    seeded(engine)
    with engine.begin() as conn:
        before = coverage.compute(conn, TODAY)
        conn.execute(exposures.delete())
        conn.execute(hedges.update().values(notional="0"))
        assert projector.replay_check(conn)["ok"] is False

        replayed = projector.rebuild(conn)

        assert replayed == 10
        assert projector.replay_check(conn)["ok"] is True
        assert coverage.compute(conn, TODAY) == before


def test_rebuild_twice_is_the_same_as_once(engine):
    seeded(engine)
    with engine.begin() as conn:
        projector.rebuild(conn)
        first = projector.state_digest(conn)
        projector.rebuild(conn)
        assert projector.state_digest(conn) == first


def test_seed_refuses_to_run_on_a_journal_that_already_has_events(engine):
    seeded(engine)
    cli.seed(engine, date(2030, 1, 1))
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(exposures)).scalar_one() == 10


def test_demo_data_shows_every_main_status(engine):
    seeded(engine)
    with engine.connect() as conn:
        statuses = {row["status"] for row in coverage.compute(conn, TODAY)["lines"]}
    assert {"conforme", "sous_couvert", "sur_couvert"} <= statuses
