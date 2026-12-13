from datetime import datetime, timezone
import time
from zoneinfo import ZoneInfo
import requests

from src.adapters.odds_provider import extract_quotes_for_match, fetch_odds_events
from src.schemas import MatchRecord, TeamMetrics, TeamState
from src.window_filter import classify_match_window

NBA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://www.nba.com/",
    "Origin": "https://www.nba.com",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "x-nba-stats-origin": "stats",
    "x-nba-stats-token": "true",
}


def _current_nba_season(now_utc: datetime) -> str:
    year = now_utc.year
    if now_utc.month >= 10:
        return f"{year}-{str(year + 1)[-2:]}"
    return f"{year - 1}-{str(year)[-2:]}"


def _fallback_nba_metrics() -> TeamMetrics:
    return TeamMetrics(
        pace=98.5,
        ortg=113.5,
        drtg=113.5,
        efg_pct=0.542,
        tov_pct=0.132,
        orb_pct=0.265,
        drb_pct=0.735,
        ft_rate=0.235,
        first_half_net_rtg=0.0,
    )


def _fetch_nba_team_stats(season: str) -> dict[int, TeamMetrics]:
    for attempt in range(1, 3):
        try:
            from nba_api.stats.endpoints import leaguedashteamstats

            adv = leaguedashteamstats.LeagueDashTeamStats(
                season=season,
                measure_type_detailed_defense="Advanced",
                per_mode_detailed="PerGame",
                headers=NBA_HEADERS,
                timeout=35,
            ).get_normalized_dict()["LeagueDashTeamStats"]

            time.sleep(0.5)
            ff = leaguedashteamstats.LeagueDashTeamStats(
                season=season,
                measure_type_detailed_defense="Four Factors",
                per_mode_detailed="PerGame",
                headers=NBA_HEADERS,
                timeout=35,
            ).get_normalized_dict()["LeagueDashTeamStats"]

            time.sleep(0.5)
            fh = leaguedashteamstats.LeagueDashTeamStats(
                season=season,
                measure_type_detailed_defense="Advanced",
                game_segment_detailed_defense="First Half",
                per_mode_detailed="PerGame",
                headers=NBA_HEADERS,
                timeout=35,
            ).get_normalized_dict()["LeagueDashTeamStats"]

            ff_map = {row["TEAM_ID"]: row for row in ff}
            fh_map = {row["TEAM_ID"]: row for row in fh}

            metrics_by_id: dict[int, TeamMetrics] = {}
            for row in adv:
                tid = int(row["TEAM_ID"])
                ff_row = ff_map.get(tid, {})
                fh_row = fh_map.get(tid, {})
                metrics_by_id[tid] = TeamMetrics(
                    pace=float(row.get("PACE") or 98.0),
                    ortg=float(row.get("OFF_RATING") or 112.0),
                    drtg=float(row.get("DEF_RATING") or 112.0),
                    efg_pct=float(ff_row.get("EFG_PCT") or row.get("EFG_PCT") or 0.54),
                    tov_pct=float(ff_row.get("TM_TOV_PCT") or row.get("TM_TOV_PCT") or 0.13),
                    orb_pct=float(ff_row.get("OREB_PCT") or row.get("OREB_PCT") or 0.27),
                    drb_pct=float(ff_row.get("DREB_PCT") or 0.72),
                    ft_rate=float(ff_row.get("FTA_RATE") or 0.24),
                    first_half_net_rtg=float(fh_row.get("NET_RATING") or row.get("NET_RATING") or 0.0),
                )
            print(f"[NBA] {len(metrics_by_id)} takim istatistigi alindi (deneme {attempt}).")
            return metrics_by_id
        except Exception as exc:
            print(f"[NBA] Takim istatistikleri deneme {attempt} hatasi: {exc}")
            time.sleep(1.5 * attempt)

    print("[NBA] stats.nba.com yanit vermedi, varsayilan baz metriklerle devam ediliyor.")
    return {}


def _fetch_nba_schedule_games() -> list[dict]:
    url = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json"
    for attempt in range(1, 4):
        try:
            resp = requests.get(url, headers={"User-Agent": NBA_HEADERS["User-Agent"]}, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            games = []
            for gd in data.get("leagueSchedule", {}).get("gameDates", []):
                games.extend(gd.get("games", []))
            print(f"[NBA] Fikstur kaydi alindi: {len(games)} mac.")
            return games
        except Exception as exc:
            print(f"[NBA] Fikstur deneme {attempt} hatasi: {exc}")
            time.sleep(2 * attempt)
    return []


def fetch_nba_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[MatchRecord]:
    season = _current_nba_season(now_utc)
    team_metrics = _fetch_nba_team_stats(season)

    games = _fetch_nba_schedule_games()
    if not games:
        return []

    odds_events = fetch_odds_events("basketball_nba")

    last_played_by_team: dict[int, datetime] = {}
    parsed_games: list[tuple[datetime, dict]] = []
    for g in games:
        dt_str = g.get("gameDateTimeUTC")
        if not dt_str:
            continue
        try:
            g_dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
            parsed_games.append((g_dt, g))
        except Exception:
            continue

    parsed_games.sort(key=lambda x: x[0])

    records: list[MatchRecord] = []
    for g_dt, g in parsed_games:
        home_info = g.get("homeTeam", {})
        away_info = g.get("awayTeam", {})
        h_id = int(home_info.get("teamId") or 0)
        a_id = int(away_info.get("teamId") or 0)

        if g_dt <= now_utc:
            if h_id:
                last_played_by_team[h_id] = g_dt
            if a_id:
                last_played_by_team[a_id] = g_dt
            continue

        win = classify_match_window(g_dt, now_utc, tz_name)
        if win is None:
            continue

        home_name = f"{home_info.get('teamCity', '')} {home_info.get('teamName', '')}".strip()
        away_name = f"{away_info.get('teamCity', '')} {away_info.get('teamName', '')}".strip()

        h_metrics = team_metrics.get(h_id) or _fallback_nba_metrics()
        a_metrics = team_metrics.get(a_id) or _fallback_nba_metrics()

        quotes = extract_quotes_for_match(odds_events, home_name, away_name, g_dt)
        if not quotes:
            continue

        h_rest = max(0, (g_dt.date() - last_played_by_team[h_id].date()).days - 1) if h_id in last_played_by_team else 2
        a_rest = max(0, (g_dt.date() - last_played_by_team[a_id].date()).days - 1) if a_id in last_played_by_team else 2

        local_str = g_dt.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d %H:%M")
        records.append(
            MatchRecord(
                match_id=f"NBA_{g.get('gameId', g_dt.strftime('%Y%m%d%H%M'))}",
                league="NBA",
                season=season,
                start_time_utc=g_dt.isoformat(),
                kickoff_local=local_str,
                target_window=win,
                regulation_minutes=48,
                home_team=TeamState(
                    team_id=f"NBA_{h_id}",
                    name=home_name,
                    side="1",
                    rest_days=h_rest,
                    is_back_to_back=(h_rest == 0),
                    lineup_confirmed=True,
                    metrics=h_metrics,
                ),
                away_team=TeamState(
                    team_id=f"NBA_{a_id}",
                    name=away_name,
                    side="2",
                    rest_days=a_rest,
                    is_back_to_back=(a_rest == 0),
                    lineup_confirmed=True,
                    metrics=a_metrics,
                ),
                quotes=quotes,
            )
        )

    print(f"[NBA] Eslesen mac sayisi: {len(records)}")
    return records
