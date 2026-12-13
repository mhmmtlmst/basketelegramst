from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests

from src.adapters.odds_provider import extract_quotes_for_match, fetch_odds_events
from src.schemas import MatchRecord, TeamMetrics, TeamState
from src.window_filter import classify_match_window

EL_BASE_V2 = "https://api-live.euroleague.net/v2/competitions/E"


def _get_latest_season_code() -> str:
    try:
        resp = requests.get(f"{EL_BASE_V2}/seasons", timeout=20)
        resp.raise_for_status()
        data = resp.json()
        items = data.get("data", data) if isinstance(data, dict) else data
        if items and isinstance(items, list):
            codes = [it.get("code") for it in items if it.get("code")]
            if codes:
                return sorted(codes)[-1]
    except Exception as exc:
        print(f"[EUROLEAGUE] Sezon kodu alinamadi, varsayilan kullaniliyor: {exc}")
    return "E2026"


def _fetch_el_team_metrics(season_code: str) -> dict[str, TeamMetrics]:
    url = f"{EL_BASE_V2}/seasons/{season_code}/stats/teams/traditional"
    try:
        resp = requests.get(url, params={"perMode": "PerGame"}, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        rows = payload.get("teams", payload.get("data", payload))
        if not isinstance(rows, list):
            return {}

        metrics_map: dict[str, TeamMetrics] = {}
        for r in rows:
            team_obj = r.get("team", {})
            tcode = str(team_obj.get("code") or r.get("teamCode") or "").strip()
            if not tcode:
                continue

            pts = float(r.get("pointsScored") or r.get("pts") or 80.0)
            pts_against = float(r.get("pointsAgainst") or r.get("oppPts") or 79.0)
            fga = float(r.get("fieldGoalsAttemptedTotal") or r.get("fga") or 60.0)
            fgm = float(r.get("fieldGoalsMadeTotal") or r.get("fgm") or 29.0)
            fg3m = float(r.get("fieldGoalsMade3") or r.get("fg3m") or 9.0)
            fta = float(r.get("freeThrowsAttempted") or r.get("fta") or 18.0)
            orb = float(r.get("offensiveRebounds") or r.get("orb") or 10.0)
            drb = float(r.get("defensiveRebounds") or r.get("drb") or 24.0)
            tov = float(r.get("turnovers") or r.get("tov") or 12.0)

            poss = max(58.0, fga - orb + tov + 0.44 * fta)
            ortg = (pts / poss) * 100.0
            drtg = (pts_against / poss) * 100.0
            efg = (fgm + 0.5 * fg3m) / max(1.0, fga)
            tov_pct = tov / poss
            orb_pct = orb / max(1.0, orb + drb)
            ft_rate = fta / max(1.0, fga)

            metrics_map[tcode] = TeamMetrics(
                pace=round(poss, 2),
                ortg=round(ortg, 2),
                drtg=round(drtg, 2),
                efg_pct=round(efg, 4),
                tov_pct=round(tov_pct, 4),
                orb_pct=round(orb_pct, 4),
                drb_pct=round(1.0 - orb_pct, 4),
                ft_rate=round(ft_rate, 4),
                first_half_net_rtg=round((ortg - drtg) * 0.85, 2),
            )
        return metrics_map
    except Exception as exc:
        print(f"[EUROLEAGUE] Takim istatistikleri cekilemedi: {exc}")
        return {}


def _fetch_el_games(season_code: str) -> list[dict]:
    url = f"{EL_BASE_V2}/seasons/{season_code}/games"
    try:
        resp = requests.get(url, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("data", payload) if isinstance(payload, dict) else payload
    except Exception as exc:
        print(f"[EUROLEAGUE] Fikstur cekilemedi: {exc}")
        return []


def fetch_euroleague_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[MatchRecord]:
    season_code = _get_latest_season_code()
    team_metrics = _fetch_el_team_metrics(season_code)
    if not team_metrics:
        return []

    games = _fetch_el_games(season_code)
    if not games:
        return []

    odds_events = fetch_odds_events("basketball_euroleague")
    records: list[MatchRecord] = []

    for g in games:
        dt_str = g.get("date") or g.get("utcDate")
        if not dt_str:
            continue
        try:
            g_dt = datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
            if g_dt.tzinfo is None:
                g_dt = g_dt.replace(tzinfo=timezone.utc)
        except Exception:
            continue

        win = classify_match_window(g_dt, now_utc, tz_name)
        if win is None:
            continue

        local_team = g.get("local", {}).get("club", g.get("home", {}))
        road_team = g.get("road", {}).get("club", g.get("away", {}))
        h_code = str(local_team.get("code") or "").strip()
        a_code = str(road_team.get("code") or "").strip()
        home_name = str(local_team.get("name") or h_code).strip()
        away_name = str(road_team.get("name") or a_code).strip()

        if h_code not in team_metrics or a_code not in team_metrics:
            continue

        quotes = extract_quotes_for_match(odds_events, home_name, away_name, g_dt)
        if not quotes:
            continue

        local_str = g_dt.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d %H:%M")
        game_code = g.get("gameCode") or g.get("code") or g_dt.strftime("%Y%m%d%H%M")
        records.append(
            MatchRecord(
                match_id=f"EL_{season_code}_{game_code}",
                league="EUROLEAGUE",
                season=season_code,
                start_time_utc=g_dt.isoformat(),
                kickoff_local=local_str,
                target_window=win,
                regulation_minutes=40,
                home_team=TeamState(
                    team_id=f"EL_{h_code}",
                    name=home_name,
                    side="1",
                    rest_days=2,
                    is_back_to_back=False,
                    lineup_confirmed=True,
                    metrics=team_metrics[h_code],
                ),
                away_team=TeamState(
                    team_id=f"EL_{a_code}",
                    name=away_name,
                    side="2",
                    rest_days=2,
                    is_back_to_back=False,
                    lineup_confirmed=True,
                    metrics=team_metrics[a_code],
                ),
                quotes=quotes,
            )
        )

    return records
