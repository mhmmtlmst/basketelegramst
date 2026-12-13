from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests

from src.adapters.odds_provider import extract_quotes_for_match, fetch_odds_events
from src.schemas import MatchRecord, TeamMetrics, TeamState
from src.window_filter import classify_match_window

EL_CANDIDATE_BASES = [
    "https://api-live.euroleague.net/v2/competitions/E",
    "https://api-live.euroleague.net/v1/competitions/E",
]


def _default_el_metrics() -> TeamMetrics:
    return TeamMetrics(
        pace=71.0,
        ortg=112.0,
        drtg=111.5,
        efg_pct=0.525,
        tov_pct=0.145,
        orb_pct=0.285,
        drb_pct=0.715,
        ft_rate=0.24,
        first_half_net_rtg=0.0,
    )


def _resolve_season_and_base() -> tuple[str, str]:
    for base in EL_CANDIDATE_BASES:
        try:
            resp = requests.get(f"{base}/seasons", timeout=20)
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            data = resp.json()
            items = data.get("data", data) if isinstance(data, dict) else data
            if isinstance(items, list):
                codes = [str(it.get("code") or it.get("seasonCode") or "").strip() for it in items]
                codes = [c for c in codes if c]
                if codes:
                    return sorted(codes)[-1], base
        except Exception as exc:
            print(f"[EUROLEAGUE] {base}/seasons kontrol hatasi: {exc}")
    return "E2026", EL_CANDIDATE_BASES[0]


def _fetch_el_team_metrics(base_url: str, season_code: str) -> dict[str, TeamMetrics]:
    candidate_paths = [
        f"{base_url}/seasons/{season_code}/stats/teams/traditional",
        f"{base_url}/seasons/{season_code}/teams/stats",
        f"{base_url}/seasons/{season_code}/standings",
    ]
    for url in candidate_paths:
        try:
            resp = requests.get(url, params={"perMode": "PerGame"}, timeout=20)
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            payload = resp.json()
            rows = (
                payload.get("teams")
                or payload.get("data")
                or payload.get("standings")
                or (payload if isinstance(payload, list) else [])
            )
            if not isinstance(rows, list) or not rows:
                continue

            metrics_map: dict[str, TeamMetrics] = {}
            for r in rows:
                team_obj = r.get("team", {}) if isinstance(r.get("team"), dict) else {}
                tcode = str(
                    team_obj.get("code")
                    or r.get("teamCode")
                    or r.get("code")
                    or team_obj.get("name")
                    or ""
                ).strip()
                if not tcode:
                    continue

                pts = float(r.get("pointsScored") or r.get("pts") or r.get("ptsFor") or 80.0)
                pts_against = float(r.get("pointsAgainst") or r.get("oppPts") or r.get("ptsAgainst") or 79.0)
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

                metrics_map[tcode.upper()] = TeamMetrics(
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
            if metrics_map:
                print(f"[EUROLEAGUE] {len(metrics_map)} takim istatistigi alindi ({url}).")
                return metrics_map
        except Exception as exc:
            print(f"[EUROLEAGUE] {url} hata: {exc}")

    print("[EUROLEAGUE] Uygun istatistik ucu bulunamadi, varsayilan metriklerle devam edilecek.")
    return {}


def _fetch_el_games(base_url: str, season_code: str) -> list[dict]:
    candidate_urls = [
        f"{base_url}/seasons/{season_code}/games",
        f"{base_url}/seasons/{season_code}/schedules",
    ]
    for url in candidate_urls:
        try:
            resp = requests.get(url, timeout=20)
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            payload = resp.json()
            rows = payload.get("data") or payload.get("games") or (payload if isinstance(payload, list) else [])
            if isinstance(rows, list) and rows:
                return rows
        except Exception as exc:
            print(f"[EUROLEAGUE] {url} fikstur hatasi: {exc}")
    return []


def fetch_euroleague_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[MatchRecord]:
    season_code, base_url = _resolve_season_and_base()
    team_metrics = _fetch_el_team_metrics(base_url, season_code)
    games = _fetch_el_games(base_url, season_code)
    odds_events = fetch_odds_events("basketball_euroleague")

    records: list[MatchRecord] = []

    for g in games:
        dt_str = g.get("date") or g.get("utcDate") or g.get("startDate")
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

        local_obj = g.get("local", {}) if isinstance(g.get("local"), dict) else {}
        road_obj = g.get("road", {}) if isinstance(g.get("road"), dict) else {}
        local_team = local_obj.get("club", local_obj) if isinstance(local_obj.get("club"), dict) else (g.get("home") or local_obj)
        road_team = road_obj.get("club", road_obj) if isinstance(road_obj.get("club"), dict) else (g.get("away") or road_obj)

        h_code = str(local_team.get("code") or local_team.get("tCode") or "").strip().upper()
        a_code = str(road_team.get("code") or road_team.get("tCode") or "").strip().upper()
        home_name = str(local_team.get("name") or local_team.get("tvCode") or h_code).strip()
        away_name = str(road_team.get("name") or road_team.get("tvCode") or a_code).strip()

        h_metrics = team_metrics.get(h_code) or team_metrics.get(home_name.upper()) or _default_el_metrics()
        a_metrics = team_metrics.get(a_code) or team_metrics.get(away_name.upper()) or _default_el_metrics()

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
                    metrics=h_metrics,
                ),
                away_team=TeamState(
                    team_id=f"EL_{a_code}",
                    name=away_name,
                    side="2",
                    rest_days=2,
                    is_back_to_back=False,
                    lineup_confirmed=True,
                    metrics=a_metrics,
                ),
                quotes=quotes,
            )
        )

    print(f"[EUROLEAGUE] Eslesen mac sayisi: {len(records)}")
    return records
