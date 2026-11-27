"""Tests for brief.projections: rows for player_projections and the chunked upsert."""
from datetime import datetime, timezone

from brief.projections import projection_rows, write_projections

NOW = datetime(2026, 11, 20, 2, 30, tzinfo=timezone.utc)


class _UpsertSb:
    """Records upsert batches and the conflict target."""

    def __init__(self) -> None:
        """No batches yet."""
        self.batches: list[list[dict]] = []
        self.on_conflict = ""

    def table(self, name: str) -> "_UpsertSb":
        """Only player_projections is expected."""
        assert name == "player_projections"
        return self

    def upsert(self, rows: list[dict], on_conflict: str) -> "_UpsertSb":
        """Record one batch."""
        self.batches.append(rows)
        self.on_conflict = on_conflict
        return self

    def execute(self) -> None:
        """No-op."""


def test_projection_rows_one_per_player_and_gw(make_proj, window):
    """One row per window GW, rounded, stamped with the target GW and run time."""
    rows = projection_rows({5: make_proj(5, 4.25)}, "2026/27", 10, window, NOW)
    assert len(rows) == len(window)
    assert rows[0] == {"season": "2026/27", "made_for_gw": 10, "gw": window[0], "player_id": 5,
                       "points": 4.25, "captain_basis": 4.25, "minutes": 90.0,
                       "generated_at": NOW.isoformat()}


def test_write_projections_upserts_in_chunks():
    """1201 rows go up as 500 + 500 + 201 on the table's PK."""
    fake = _UpsertSb()
    assert write_projections(fake, [{"x": i} for i in range(1201)]) == 1201
    assert [len(b) for b in fake.batches] == [500, 500, 201]
    assert fake.on_conflict == "season,made_for_gw,gw,player_id"
