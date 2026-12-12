from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from src.schemas import MatchRecord, OddsQuote, TeamMetrics, TeamState
from src.window_filter import classify_match_window


def fetch_euroleague_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[MatchRecord]:
    sample_kickoff = (now_utc + timedelta(hours=10)).astimezone(timezone.utc)
    win = classify_match_window(sample_kickoff, now_utc, tz_name)
    if win is None:
        return []

    local_str = sample_kickoff.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d %H:%M")
    return [
        MatchRecord(
            match_id=f"EL_{sample_kickoff.strftime('%Y%m%d')}_001",
            league="EUROLEAGUE",
            start_time_utc=sample_kickoff.isoformat(),
            kickoff_local=local_str,
            target_window=win,
            regulation_minutes=40,
            home_team=TeamState(
                team_id="EL_PAN",
                name="Panathinaikos",
                side="1",
                rest_days=3,
                is_back_to_back=False,
                travel_km=0.0,
                lineup_confirmed=True,
                metrics=TeamMetrics(
                    pace=71.2,
                    ortg=114.5,
                    drtg=107.6,
                    efg_pct=0.548,
                    tov_pct=0.122,
                    orb_pct=0.315,
                    ft_rate=0.268,
                    first_half_net_rtg=5.1,
                ),
            ),
            away_team=TeamState(
                team_id="EL_OLY",
                name="Olympiacos",
                side="2",
                rest_days=2,
                is_back_to_back=False,
                travel_km=15.0,
                lineup_confirmed=True,
                metrics=TeamMetrics(
                    pace=69.5,
                    ortg=112.4,
                    drtg=108.9,
                    efg_pct=0.532,
                    tov_pct=0.120,
                    orb_pct=0.295,
                    ft_rate=0.242,
                    first_half_net_rtg=2.8,
                ),
            ),
            quotes=[
                OddsQuote(selection_code="HMS1", line=-3.5, odds=1.92),
                OddsQuote(selection_code="HMS2", line=3.5, odds=1.92),
                OddsQuote(selection_code="UST", line=157.5, odds=1.90),
                OddsQuote(selection_code="ALT", line=157.5, odds=1.90),
                OddsQuote(selection_code="MS1", odds=1.58),
                OddsQuote(selection_code="MS2", odds=2.45),
            ],
        )
    ]
