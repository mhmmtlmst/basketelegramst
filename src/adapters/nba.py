from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo
import requests

from src.schemas import MatchRecord, TeamMetrics, TeamState
from src.window_filter import classify_match_window

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _current_nba_season(now_utc: datetime) -> str:
    year = now_utc.year
    if now_utc.month >= 10:
        return f"{year}-{str(year + 1)[-2:]}"
    return f"{year - 1}-{str(year)[-2:]}"


def _fetch_espn_nba_team_metrics() -> dict[str, TeamMetrics]:
    """ESPN NBA standings uzerinden mac basi atilan/yenilen sayi ve tempo/rating metriklerini ceker."""
    url = "https://site.web.api.espn.com/apis/v2/sports/basketball/nba/standings"
    metrics: dict[str, TeamMetrics] = {}
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        def _walk(node):
            if isinstance(node, dict):
                if "team" in node and "stats" in node:
                    t = node["team"]
                    tname = str(t.get("displayName") or t.get("name") or "").strip()
                    abbr = str(t.get("abbreviation") or "").strip()
                    stat_map = {}
                    for st in node.get("stats", []):
                        k = st.get("name") or st.get("abbreviation")
                        v = st.get("value")
                        if k is not None and v is not None:
                            try:
                                stat_map[str(k)] = float(v)
                            except Exception:
                                pass
                    ppg = stat_map.get("avgPointsFor") or stat_map.get("pointsFor") or 113.5
                    oppg = stat_map.get("avgPointsAgainst") or stat_map.get("pointsAgainst") or 113.5
                    if ppg > 1500:  # toplam sezon sayisiysa mac sayisina bol
                        gp = max(1.0, stat_map.get("gamesPlayed") or (stat_map.get("wins", 10) + stat_map.get("losses", 10)))
                        ppg = ppg / gp
                        oppg = oppg / gp

                    pace = 98.5
                    ortg = (ppg / pace) * 100.0
                    drtg = (oppg / pace) * 100.0
                    tm = TeamMetrics(
                        pace=round(pace, 2),
                        ortg=round(ortg, 2),
                        drtg=round(drtg, 2),
                        first_half_net_rtg=round((ortg - drtg) * 0.85, 2),
                    )
                    if tname:
                        metrics[_norm(tname)] = tm
                    if abbr:
                        metrics[_norm(abbr)] = tm
                for v in node.values():
                    _walk(v)
            elif isinstance(node, list):
                for item in node:
                    _walk(item)

        _walk(data)
        print(f"[NBA] ESPN uzerinden {len(metrics)} takim anahtari alindi.")
    except Exception as exc:
        print(f"[NBA] Standings metrik hatasi: {exc}")
    return metrics


def _fallback_nba_metrics() -> TeamMetrics:
    return TeamMetrics(pace=98.5, ortg=113.5, drtg=113.5, first_half_net_rtg=0.0)


def fetch_nba_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[MatchRecord]:
    season = _current_nba_season(now_utc)
    team_metrics = _fetch_espn_nba_team_metrics()
    local_tz = ZoneInfo(tz_name)
    base_date = now_utc.astimezone(local_tz).date()

    # TR takvimindeki TODAY ve TOMORROW maclarini yakalamak icin 3 gunluk ESPN scoreboard taranir
    candidate_dates = [
        (base_date - timedelta(days=1)).strftime("%Y%m%d"),
        base_date.strftime("%Y%m%d"),
        (base_date + timedelta(days=1)).strftime("%Y%m%d"),
        (base_date + timedelta(days=2)).strftime("%Y%m%d"),
    ]

    seen_ids: set[str] = set()
    records: list[MatchRecord] = []

    for d_str in candidate_dates:
        url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={d_str}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            events = resp.json().get("events", [])
        except Exception as exc:
            print(f"[NBA] Scoreboard ({d_str}) hatasi: {exc}")
            continue

        for ev in events:
            ev_id = str(ev.get("id") or "")
            if not ev_id or ev_id in seen_ids:
                continue
            seen_ids.add(ev_id)

            dt_str = ev.get("date")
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

            comps = ev.get("competitions", [])
            if not comps:
                continue
            competitors = comps[0].get("competitors", [])
            home_comp = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away_comp = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home_comp or not away_comp:
                continue

            h_team = home_comp.get("team", {})
            a_team = away_comp.get("team", {})
            home_name = str(h_team.get("displayName") or h_team.get("name") or "Home").strip()
            away_name = str(a_team.get("displayName") or a_team.get("name") or "Away").strip()
            h_abbr = str(h_team.get("abbreviation") or "").strip()
            a_abbr = str(a_team.get("abbreviation") or "").strip()

            h_metrics = (
                team_metrics.get(_norm(home_name))
                or team_metrics.get(_norm(h_abbr))
                or _fallback_nba_metrics()
            )
            a_metrics = (
                team_metrics.get(_norm(away_name))
                or team_metrics.get(_norm(a_abbr))
                or _fallback_nba_metrics()
            )

            local_str = g_dt.astimezone(local_tz).strftime("%Y-%m-%d %H:%M")
            records.append(
                MatchRecord(
                    match_id=f"NBA_{ev_id}",
                    league="NBA",
                    season=season,
                    start_time_utc=g_dt.isoformat(),
                    kickoff_local=local_str,
                    target_window=win,
                    regulation_minutes=48,
                    home_team=TeamState(
                        team_id=f"NBA_{h_abbr or _norm(home_name)}",
                        name=home_name,
                        side="1",
                        metrics=h_metrics,
                    ),
                    away_team=TeamState(
                        team_id=f"NBA_{a_abbr or _norm(away_name)}",
                        name=away_name,
                        side="2",
                        metrics=a_metrics,
                    ),
                )
            )

    print(f"[NBA] Analize hazir mac sayisi: {len(records)}")
    return records
