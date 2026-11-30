from __future__ import annotations

from fxhedge import journal
from fxhedge.db import events


def _three_events(conn):
    for n in range(3):
        journal.append(conn, "PolicySet", {"buckets": [], "n": n}, "test")


def test_chain_of_untouched_journal_is_valid(engine):
    with engine.begin() as conn:
        _three_events(conn)
        result = journal.verify_chain(conn)
    assert result["ok"] is True
    assert result["count"] == 3


def test_empty_journal_is_valid(engine):
    with engine.connect() as conn:
        assert journal.verify_chain(conn) == {
            "ok": True,
            "count": 0,
            "head_hash": journal.GENESIS_HASH,
        }


def test_each_event_points_to_the_previous_hash(engine):
    with engine.begin() as conn:
        _three_events(conn)
        stored = journal.read_all(conn)
    assert stored[0].prev_hash == journal.GENESIS_HASH
    assert stored[1].prev_hash == stored[0].hash
    assert stored[2].prev_hash == stored[1].hash


def test_editing_a_payload_is_detected_at_that_event(engine):
    with engine.begin() as conn:
        _three_events(conn)
        conn.execute(
            events.update().where(events.c.seq == 2).values(payload='{"buckets":[],"n":99}')
        )
        result = journal.verify_chain(conn)
    assert result["ok"] is False
    assert result["first_bad_seq"] == 2


def test_changing_the_actor_is_detected(engine):
    with engine.begin() as conn:
        _three_events(conn)
        conn.execute(events.update().where(events.c.seq == 1).values(actor="quelqu'un d'autre"))
        result = journal.verify_chain(conn)
    assert result["ok"] is False
    assert result["first_bad_seq"] == 1


def test_deleting_an_event_is_detected(engine):
    with engine.begin() as conn:
        _three_events(conn)
        conn.execute(events.delete().where(events.c.seq == 2))
        result = journal.verify_chain(conn)
    assert result["ok"] is False
    assert result["first_bad_seq"] == 2


def test_deleting_the_last_event_is_not_detected_by_the_chain_alone(engine):
    """Limite connue : sans ancrage externe du dernier hachage, tronquer la fin passe."""
    with engine.begin() as conn:
        _three_events(conn)
        conn.execute(events.delete().where(events.c.seq == 3))
        result = journal.verify_chain(conn)
    assert result["ok"] is True
    assert result["count"] == 2
