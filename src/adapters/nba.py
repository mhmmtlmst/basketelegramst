from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from src.schemas import MatchRecord, OddsQuote, TeamMetrics, TeamState
from src.window_filter import classify_match_window


def fetch_nba_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[MatchRecord]:
    sample_kickoff = (now_utc + timedelta(hours=18)).astimezone(timezone.utc)
    win = classify_match_window(sample_kickoff, now_utc, tz_name)
    if win is None:
        return []

    local_str = sample_kickoff.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d %H:%M")
    return [
        MatchRecord(
            match_id=f"NBA_{sample_kickoff.strftime('%Y%m%d')}_001",
            league="NBA",
            start_time_utc=sample_kickoff.isoformat(),
            kickoff_local=local_str,
            target_window=win,
            regulation_minutes=48,
            home_team=TeamState(
                team_id="NBA_BOS",
                name="Boston Celtics",
                side="1",
                rest_days=2,
                is_back_to_back=False,
                travel_km=0.0,
                lineup_confirmed=True,
                metrics=TeamMetrics(
                    pace=99.2,
                    ortg=118.4,
                    drtg=110.2,
                    efg_pct=0.565,
                    tov_pct=0.118,
                    orb_pct=0.275,
                    ft_rate=0.235,
                    first_half_net_rtg=6.4,
                ),
            ),
            away_team=TeamState(
                team_id="NBA_NYK",
                name="New York Knicks",
                side="2",
                rest_days=1,
                is_back_to_back=True,
                travel_km=340.0,
                lineup_confirmed=True,
                metrics=TeamMetrics(
                    pace=97.6,
                    ortg=115.1,
                    drtg=112.8,
                    efg_pct=0.542,
                    tov_pct=0.125,
                    orb_pct=0.290,
                    ft_rate=0.255,
                    first_half_net_rtg=1.5,
                ),
            ),
            quotes=[
                OddsQuote(selection_code="HMS1", line=-5.5, odds=1.91),
                OddsQuote(selection_code="HMS2", line=5.5, odds=1.93),
                OddsQuote(selection_code="ALT", line=224.5, odds=1.90),
                OddsQuote(selection_code="UST", line=224.5, odds=1.90),
                OddsQuote(selection_code="IY1", odds=1.55),
                OddsQuote(selection_code="IY_MS_1_1", odds=2.15),
            ],
        )
    ]
