from typing import Literal, Optional
from pydantic import BaseModel, Field


class MissingPlayer(BaseModel):
    player_id: str
    name: str
    status: Literal["OUT", "DOUBTFUL", "QUESTIONABLE", "GTD"] = "OUT"
    impact_rating: float = 0.0
    usage_share: float = 0.0


class TeamMetrics(BaseModel):
    pace: float
    ortg: float
    drtg: float
    efg_pct: float = 0.53
    tov_pct: float = 0.14
    orb_pct: float = 0.27
    drb_pct: float = 0.73
    ft_rate: float = 0.24
    first_half_net_rtg: float = 0.0


class TeamState(BaseModel):
    team_id: str
    name: str
    side: Literal["1", "2"]
    rest_days: int = 2
    is_back_to_back: bool = False
    travel_km: float = 0.0
    lineup_confirmed: bool = True
    missing_players: list[MissingPlayer] = Field(default_factory=list)
    metrics: TeamMetrics


class MatchRecord(BaseModel):
    match_id: str
    league: Literal["EUROLEAGUE", "NBA"]
    season: str = "2026-27"
    start_time_utc: str
    kickoff_local: str
    target_window: Literal["TODAY", "TOMORROW"]
    regulation_minutes: int
    home_team: TeamState
    away_team: TeamState
