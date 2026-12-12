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
    efg_pct: float
    tov_pct: float
    orb_pct: float
    drb_pct: float = 0.70
    ft_rate: float = 0.25
    first_half_net_rtg: float = 0.0


class TeamState(BaseModel):
    team_id: str
    name: str
    side: Literal["1", "2"]
    rest_days: int = 2
    is_back_to_back: bool = False
    travel_km: float = 0.0
    lineup_confirmed: bool = False
    missing_players: list[MissingPlayer] = Field(default_factory=list)
    metrics: TeamMetrics


class OddsQuote(BaseModel):
    selection_code: Literal[
        "MS1", "MS2",
        "IY1", "IY2",
        "HMS1", "HMS2",
        "HIY1", "HIY2",
        "IY_MS_1_1", "IY_MS_2_2", "IY_MS_1_2", "IY_MS_2_1",
        "ALT", "UST",
    ]
    odds: float
    line: Optional[float] = None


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
    quotes: list[OddsQuote] = Field(default_factory=list)
