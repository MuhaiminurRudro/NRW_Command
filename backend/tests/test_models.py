"""Phase 1: database schema and simulated clock."""
from __future__ import annotations

from sqlalchemy import inspect

from app.timeutil import dhaka_str, iso_z, parse_utc


def test_all_tables_created(client):
    from app import db
    from app.models import EXPECTED_TABLES

    assert set(inspect(db.get_engine()).get_table_names()) == EXPECTED_TABLES


def test_clock_moves_forward_only_unless_reset(client):
    from app import db
    from app.clock import get_as_of, reset_as_of, set_as_of

    with db.new_session() as s:
        assert iso_z(get_as_of(s)) == "2025-12-01T18:30:00Z"
        set_as_of(s, parse_utc("2025-12-02T06:00:00Z"))
        assert iso_z(get_as_of(s)) == "2025-12-02T06:00:00Z"
        set_as_of(s, parse_utc("2025-12-01T00:00:00Z"))  # backwards: ignored
        assert iso_z(get_as_of(s)) == "2025-12-02T06:00:00Z"
        reset_as_of(s)
        assert iso_z(get_as_of(s)) == "2025-12-01T18:30:00Z"


def test_time_helpers():
    dt = parse_utc("2025-12-01T14:32:00Z")
    assert dt.tzinfo is None
    assert iso_z(dt) == "2025-12-01T14:32:00Z"
    assert dhaka_str(dt) == "2025-12-01 20:32"
    assert iso_z(parse_utc("2025-12-01T20:32:00+06:00")) == "2025-12-01T14:32:00Z"
