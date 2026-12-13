from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re
from typing import Any
import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.euroleaguebasketball.net",
    "Referer": "https://www.euroleaguebasketball.net/",
}

LEAGUE_PRIOR_CONFIG: dict[str, dict[str, Any]] = {
    "NBA": {
        "sport_paths": ["basketball/nba/scoreboard"],
        "prior_ppg": 112.0,
        "prior_oppg": 112.0,
        "prior_pace": 98.5,
        "min_pace": 80.0,
        "max_pace": 115.0,
        "half_periods": 2,
    },
    "EUROLEAGUE": {
        "sport_paths": [
            "basketball/mens-euroleague/scoreboard",
            "basketball/euroleague/scoreboard",
        ],
        "prior_ppg": 80.5,
        "prior_oppg": 80.5,
        "prior_pace": 71.5,
        "min_pace": 60.0,
        "max_pace": 86.0,
        "half_periods": 2,
    },
}


def norm_team(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _extract_first_half_points(comp_team: dict[str, Any], half_periods: int = 2) -> float | None:
    linescores = comp_team.get("linescores")
    if not isinstance(linescores, list) or len(linescores) < half_periods:
        return None
    total_h1 = 0.0
    for idx in range(half_periods):
        item = linescores[idx]
        if not isinstance(item, dict):
            return None
        try:
            total_h1 += float(item.get("value"))
        except (TypeError, ValueError):
            return None
    return total_h1


def _find_first_str(obj: Any, keys_hint: tuple[str, ...]) -> str:
    if isinstance(obj, str) and obj.strip():
        return obj.strip()
    if isinstance(obj, dict):
        for k in keys_hint:
            if k in obj and isinstance(obj[k], str) and obj[k].strip():
                return obj[k].strip()
        for v in obj.values():
            if isinstance(v, (dict, list)):
                found = _find_first_str(v, keys_hint)
                if found:
                    return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_first_str(v, keys_hint)
            if found:
                return found
    return ""


def _find_first_num(obj: Any, keys_hint: tuple[str, ...]) -> float | None:
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return float(obj)
    if isinstance(obj, dict):
        for k in keys_hint:
            if k in obj and obj[k] is not None:
                try:
                    return float(obj[k])
                except (TypeError, ValueError):
                    pass
        for v in obj.values():
            if isinstance(v, (dict, list)):
                found = _find_first_num(v, keys_hint)
                if found is not None:
                    return found
    return None


def _parse_el_datetime(item: dict[str, Any]) -> datetime | None:
    for key, val in item.items():
        if not isinstance(val, str) or not val.strip():
            continue
        kl = key.lower()
        if "date" not in kl and "time" not in kl:
            continue
        s = val.strip()
        if s.isdigit():
            continue
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        m_iso = re.search(r"(\d{4}-\d{2}-\d{2})", s)
        if m_iso:
            try:
                return datetime.strptime(m_iso.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except Exception:
                pass
    return None


def _fetch_el_official_completed(
    league: str,
    now_utc: datetime,
    start_limit: datetime,
    seen_ids: set[str],
) -> list[dict[str, Any]]:
    games: list[dict[str, Any]] = []
    season_year = now_utc.year if now_utc.month >= 8 else now_utc.year - 1
    season_codes = [f"E{season_year}", f"E{season_year - 1}"]
    urls: list[str] = []
    for sc in season_codes:
        urls.append(f"https://api-live.euroleague.net/v2/competitions/E/seasons/{sc}/games")
        urls.append(f"https://api-live.euroleague.net/v3/competitions/E/seasons/{sc}/games")

    raw_games: list[dict[str, Any]] = []
    for url in urls:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            if isinstance(payload, list):
                items = [x for x in payload if isinstance(x, dict)]
            elif isinstance(payload, dict):
                items = []
                for key in ("data", "games", "items", "Rows"):
                    if isinstance(payload.get(key), list):
                        items = [x for x in payload[key] if isinstance(x, dict)]
                        break
            else:
                items = []
            if items:
                raw_games = items
                break
        except Exception:
            continue

    for item in raw_games:
        played = item.get("played")
        status_str = str(item.get("status") or "").lower()
        if not bool(played is True or status_str in {"result", "finished", "final", "completed"}):
            continue

        game_code = str(
            item.get("gameCode") or item.get("identifier") or item.get("id") or item.get("code") or ""
        ).strip()
        if not game_code or game_code in seen_ids:
            continue

        home_name = _find_first_str(item.get("local") or item.get("home") or item, ("name", "clubName", "title", "code"))
        away_name = _find_first_str(item.get("road") or item.get("away") or item, ("name", "clubName", "title", "code"))
        home_pts = _find_first_num(item.get("local") or item.get("home") or item, ("score", "points", "pts"))
        away_pts = _find_first_num(item.get("road") or item.get("away") or item, ("score", "points", "pts"))
        if not home_name or not away_name or home_pts is None or away_pts is None:
            continue

        start_dt = _parse_el_datetime(item)
        if start_dt is None or not (start_limit <= start_dt <= now_utc):
            continue

        seen_ids.add(game_code)
        games.append(
            {
                "league": league,
                "home_name": home_name,
                "away_name": away_name,
                "home_pts": home_pts,
                "away_pts": away_pts,
                "home_h1": None,
                "away_h1": None,
                "start_dt": start_dt,
            }
        )
    return games


def fetch_completed_history_games(league: str, now_utc: datetime, days_back: int = 90) -> list[dict[str, Any]]:
    cfg = LEAGUE_PRIOR_CONFIG.get(league)
    if not cfg:
        return []

    start_limit = now_utc - timedelta(days=days_back + 2)
    seen_ids: set[str] = set()
    games: list[dict[str, Any]] = []
    sport_paths: list[str] = list(cfg.get("sport_paths") or [])
    half_periods = int(cfg.get("half_periods", 2))

    for offset in range(days_back, 0, -1):
        day = (now_utc - timedelta(days=offset)).strftime("%Y%m%d")
        day_events: list[dict[str, Any]] = []

        for sport_path in sport_paths:
            url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_path}?dates={day}"
            try:
                resp = requests.get(url, headers=HEADERS, timeout=20)
                resp.raise_for_status()
                evs = resp.json().get("events", [])
                if isinstance(evs, list) and evs:
                    day_events = evs
                    break
            except Exception:
                continue

        for ev in day_events:
            ev_id = str(ev.get("id") or "")
            if not ev_id or ev_id in seen_ids:
                continue

            comps = ev.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]
            if not bool(comp.get("status", {}).get("type", {}).get("completed")):
                continue

            competitors = comp.get("competitors", [])
            home_c = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away_c = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home_c or not away_c:
                continue

            home_name = str(home_c.get("team", {}).get("displayName") or "").strip()
            away_name = str(away_c.get("team", {}).get("displayName") or "").strip()
            if not home_name or not away_name:
                continue

            try:
                home_pts = float(home_c.get("score"))
                away_pts = float(away_c.get("score"))
            except (TypeError, ValueError):
                continue

            start_date_str = str(ev.get("date") or "")
            try:
                start_dt = datetime.fromisoformat(start_date_str.replace("Z", "+00:00"))
                if start_dt.tzinfo is None:
                    start_dt = start_dt.replace(tzinfo=timezone.utc)
            except Exception:
                start_dt = datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone.utc)

            if not (start_limit <= start_dt <= now_utc):
                continue

            seen_ids.add(ev_id)
            games.append(
                {
                    "league": league,
                    "home_name": home_name,
                    "away_name": away_name,
                    "home_pts": home_pts,
                    "away_pts": away_pts,
                    "home_h1": _extract_first_half_points(home_c, half_periods=half_periods),
                    "away_h1": _extract_first_half_points(away_c, half_periods=half_periods),
                    "start_dt": start_dt,
                }
            )

    if league == "EUROLEAGUE" and not games:
        games.extend(_fetch_el_official_completed(league, now_utc, start_limit, seen_ids))

    games.sort(key=lambda g: g["start_dt"])
    return games


def _rest_adjustment(
    team_name: str,
    game_dt: datetime,
    last_game_dt_by_team: dict[str, datetime],
) -> tuple[float, float]:
    prev_dt = last_game_dt_by_team.get(norm_team(team_name))
    if prev_dt is None:
        return 0.0, 0.0

    hours_diff = max(0.0, (game_dt - prev_dt).total_seconds() / 3600.0)
    if hours_diff <= 28.0:
        return -2.2, -3.0
    if hours_diff >= 72.0:
        return 1.0, 2.0
    return 0.0, 0.0


def _estimate_game_possessions(
    home_pts: float,
    away_pts: float,
    est_game_pace: float,
    prior_ppg: float,
    prior_pace: float,
    min_pace: float,
    max_pace: float,
) -> float:
    total_pts = max(0.0, float(home_pts) + float(away_pts))
    pts_per_poss_prior = max(prior_ppg * 2.0, 1.0) / max(prior_pace, 50.0)
    implied_poss = total_pts / max(pts_per_poss_prior, 0.5)
    blended_poss = (implied_poss * 0.45) + (est_game_pace * 0.55)
    return max(min_pace, min(max_pace, blended_poss))


def build_backtest_aligned_team_metrics(
    team_name: str,
    league: str,
    game_dt: datetime,
    history_by_team: dict[str, list[dict[str, float | None]]],
    last_game_dt_by_team: dict[str, datetime],
) -> dict[str, float]:
    cfg = LEAGUE_PRIOR_CONFIG[league]
    rows = history_by_team.get(norm_team(team_name), [])
    rest_pts, rest_conf = _rest_adjustment(team_name, game_dt, last_game_dt_by_team)

    if len(rows) < 3:
        prior_ppg = float(cfg["prior_ppg"]) + rest_pts
        prior_oppg = float(cfg["prior_oppg"]) - (rest_pts * 0.5)
        prior_pace = float(cfg["prior_pace"])
        return {
            "ppg": round(prior_ppg, 2),
            "oppg": round(prior_oppg, 2),
            "pace": prior_pace,
            "ortg": round((prior_ppg / max(prior_pace, 50.0)) * 100.0, 2),
            "drtg": round((prior_oppg / max(prior_pace, 50.0)) * 100.0, 2),
            "h1_ppg": round(prior_ppg * 0.49, 2),
            "h1_oppg": round(prior_oppg * 0.49, 2),
            "rest_conf": rest_conf,
            "form_delta": 0.0,
        }

    recent_15 = rows[-15:]
    n15 = float(len(recent_15))
    base_ppg = sum(float(r["for_pts"] or 0.0) for r in recent_15) / n15
    base_oppg = sum(float(r["against_pts"] or 0.0) for r in recent_15) / n15
    raw_pace = sum(float(r["est_pace"] or cfg["prior_pace"]) for r in recent_15) / n15
    pace = max(float(cfg["min_pace"]), min(float(cfg["max_pace"]), raw_pace))

    recent_5 = rows[-5:]
    n5 = float(len(recent_5))
    form5_ppg = sum(float(r["for_pts"] or 0.0) for r in recent_5) / n5
    form5_oppg = sum(float(r["against_pts"] or 0.0) for r in recent_5) / n5

    blended_ppg = (base_ppg * 0.65) + (form5_ppg * 0.35) + rest_pts
    blended_oppg = (base_oppg * 0.65) + (form5_oppg * 0.35) - (rest_pts * 0.5)
    form_delta = (form5_ppg - form5_oppg) - (base_ppg - base_oppg)

    h1_rows = [r for r in recent_15 if r.get("h1_for") is not None and r.get("h1_against") is not None]
    if len(h1_rows) >= 2:
        nh = float(len(h1_rows))
        h1_ppg = sum(float(r["h1_for"] or 0.0) for r in h1_rows) / nh
        h1_oppg = sum(float(r["h1_against"] or 0.0) for r in h1_rows) / nh
    else:
        h1_ppg = blended_ppg * 0.49
        h1_oppg = blended_oppg * 0.49

    ortg = (blended_ppg / max(pace, 50.0)) * 100.0
    drtg = (blended_oppg / max(pace, 50.0)) * 100.0

    return {
        "ppg": round(blended_ppg, 2),
        "oppg": round(blended_oppg, 2),
        "pace": round(pace, 2),
        "ortg": round(ortg, 2),
        "drtg": round(drtg, 2),
        "h1_ppg": round(h1_ppg, 2),
        "h1_oppg": round(h1_oppg, 2),
        "rest_conf": rest_conf,
        "form_delta": round(form_delta, 2),
    }


def build_league_histories(
    leagues: tuple[str, ...] = ("NBA", "EUROLEAGUE"),
    now_utc: datetime | None = None,
    days_back: int = 90,
) -> tuple[
    dict[str, dict[str, list[dict[str, float | None]]]],
    dict[str, dict[str, datetime]],
]:
    ref_now = now_utc or datetime.now(timezone.utc)
    history_by_league: dict[str, dict[str, list[dict[str, float | None]]]] = {
        lg: defaultdict(list) for lg in leagues
    }
    last_dt_by_league: dict[str, dict[str, datetime]] = {
        lg: {} for lg in leagues
    }

    for lg in leagues:
        cfg = LEAGUE_PRIOR_CONFIG.get(lg)
        if not cfg:
            continue
        games = fetch_completed_history_games(lg, ref_now, days_back=days_back)
        team_hist = history_by_league[lg]
        last_dt_map = last_dt_by_league[lg]

        for g in games:
            home_name = g["home_name"]
            away_name = g["away_name"]
            home_pts = float(g["home_pts"])
            away_pts = float(g["away_pts"])
            home_h1 = g.get("home_h1")
            away_h1 = g.get("away_h1")
            game_dt = g["start_dt"]

            hm = build_backtest_aligned_team_metrics(home_name, lg, game_dt, team_hist, last_dt_map)
            am = build_backtest_aligned_team_metrics(away_name, lg, game_dt, team_hist, last_dt_map)

            est_game_pace = max(
                float(cfg["min_pace"]),
                min(float(cfg["max_pace"]), (hm["pace"] + am["pace"]) * 0.5),
            )
            est_poss = _estimate_game_possessions(
                home_pts=home_pts,
                away_pts=away_pts,
                est_game_pace=est_game_pace,
                prior_ppg=float(cfg["prior_ppg"]),
                prior_pace=float(cfg["prior_pace"]),
                min_pace=float(cfg["min_pace"]),
                max_pace=float(cfg["max_pace"]),
            )

            team_hist[norm_team(home_name)].append(
                {
                    "for_pts": home_pts,
                    "against_pts": away_pts,
                    "h1_for": float(home_h1) if home_h1 is not None else None,
                    "h1_against": float(away_h1) if away_h1 is not None else None,
                    "est_pace": est_poss,
                }
            )
            team_hist[norm_team(away_name)].append(
                {
                    "for_pts": away_pts,
                    "against_pts": home_pts,
                    "h1_for": float(away_h1) if away_h1 is not None else None,
                    "h1_against": float(home_h1) if home_h1 is not None else None,
                    "est_pace": est_poss,
                }
            )
            last_dt_map[norm_team(home_name)] = game_dt
            last_dt_map[norm_team(away_name)] = game_dt

    return history_by_league, last_dt_by_league
