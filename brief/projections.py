"""Rows for `player_projections` (migration 0015): every player's projection per brief run.

Saved so projected vs actual points can be measured later. Upserted on the PK, so the last
run before a GW's deadline is what remains for that GW.
"""
import logging
from datetime import datetime
from typing import Any

from brief.model import Projection

log = logging.getLogger(__name__)

BATCH = 500
CONFLICT = "season,made_for_gw,gw,player_id"


def projection_rows(projs: dict[int, Projection], season: str, made_for_gw: int,
                    window: list[int], generated_at: datetime) -> list[dict]:
    """One row per player per window GW."""
    rows = []
    for pid, proj in projs.items():
        for gw in window:
            rows.append({
                "season": season, "made_for_gw": made_for_gw, "gw": gw, "player_id": pid,
                "points": round(proj.points.get(gw, 0.0), 2),
                "captain_basis": round(proj.captain_basis.get(gw, 0.0), 2),
                "minutes": round(proj.exp_minutes.get(gw, 0.0), 2),
                "generated_at": generated_at.isoformat(),
            })
    return rows


def write_projections(sb: Any, rows: list[dict]) -> int:
    """Upsert the rows in chunks of BATCH; return how many were written."""
    for start in range(0, len(rows), BATCH):
        sb.table("player_projections").upsert(rows[start:start + BATCH], on_conflict=CONFLICT).execute()
    log.info("Upserted %d player_projections rows", len(rows))
    return len(rows)
