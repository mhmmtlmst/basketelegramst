from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import re
import sys
from typing import Any
import requests

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    import yaml as _yaml
except Exception:
    _yaml = None

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.euroleaguebasketball.net",
    "Referer": "https://www.euroleaguebasketball.net/",
}

DEFAULT_ODDS_BY_MARKET: dict[str, float] = {
    "MS1": 1.65,
    "MS2": 1.65,
    "IY1": 1.68,
    "IY2": 1.68,
    "HMS1": 1.82,
    "HMS2": 1.82,
    "HIY1": 1.82,
    "HIY2": 1.82,
    "ALT": 1.82,
    "UST": 1.82,
    "IY_MS_1_1": 2.10,
    "IY_MS_2_2": 2.10,
}

LEAGUE_CONFIG: dict[str, dict[str, Any]] = {
    "NBA": {
        "sport_paths": ["basketball/nba/scoreboard"],
        "id_prefix": "NBA_",
        "prior_ppg": 112.0,
        "prior_oppg": 112.0,
        "prior_pace": 98.5,
        "min_pace": 80.0,
        "max_pace": 115.0,
        "home_court_pts": 1.1,
        "margin_std": 11.5,
        "total_std": 12.0,
        "half_periods": 2,
    },
    "EUROLEAGUE": {
        "sport_paths": [
            "basketball/mens-euroleague/scoreboard",
            "basketball/euroleague/scoreboard",
        ],
        "id_prefix": "EL_",
        "prior_ppg": 80.5,
        "prior_oppg": 80.5,
        "prior_pace": 71.5,
        "min_pace": 60.0,
        "max_pace": 86.0,
        "home_court_pts": 1.6,
        "margin_std": 9.8,
        "total_std": 10.5,
        "half_periods": 2,
    },
}


def _read_stake_from_settings(path: str = "config/settings.yml") -> float:
    cfg_path = ROOT_DIR / path
    if _yaml is not None and cfg_path.exists():
        try:
            data = _yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                val = data.get("bankroll", {}).get("default_stake_try", 600)
                return float(val)
        except Exception:
            pass
    return 600.0


def _norm_team(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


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


def _find_first_str_in_obj(obj: Any, keys_hint: tuple[str, ...]) -> str:
    if isinstance(obj, str) and obj.strip():
        return obj.strip()
    if isinstance(obj, dict):
        for k in keys_hint:
            if k in obj and isinstance(obj[k], str) and obj[k].strip():
                return obj[k].strip()
        for k in keys_hint:
            if k in obj and isinstance(obj[k], dict):
                found = _find_first_str_in_obj(obj[k], ("name", "clubName", "title", "code", "alias"))
                if found:
                    return found
        for v in obj.values():
            if isinstance(v, (dict, list)):
                found = _find_first_str_in_obj(v, keys_hint)
                if found:
                    return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_first_str_in_obj(v, keys_hint)
            if found:
                return found
    return ""


def _find_first_num_in_obj(obj: Any, keys_hint: tuple[str, ...]) -> float | None:
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return float(obj)
    if isinstance(obj, dict):
        for k in keys_hint:
            if k in obj and obj[k] is not None:
                try:
                    return float(obj[k])
                except (TypeError, ValueError):
                    pass
        for k in keys_hint:
            if k in obj and isinstance(obj[k], dict):
                found = _find_first_num_in_obj(obj[k], ("score", "points", "pts", "value", "total"))
                if found is not None:
                    return found
        for v in obj.values():
            if isinstance(v, (dict, list)):
                found = _find_first_num_in_obj(v, keys_hint)
                if found is not None:
                    return found
    return None


def _extract_el_team_name(item: dict[str, Any], side: str) -> str:
    if side == "home":
        direct_keys = ("homeName", "localName", "homeTeam", "localTeam", "local", "home")
    else:
        direct_keys = ("awayName", "roadName", "awayTeam", "roadTeam", "road", "away")

    for k in direct_keys:
        val = item.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, dict):
            found = _find_first_str_in_obj(val, ("name", "clubName", "club", "title", "code"))
            if found:
                return found

    side_tokens = ("home", "local") if side == "home" else ("away", "road")
    for k, v in item.items():
        kl = k.lower()
        if any(t in kl for t in side_tokens) and ("name" in kl or "club" in kl or "team" in kl):
            found = _find_first_str_in_obj(v, ("name", "clubName", "club", "title", "code"))
            if found:
                return found
    return ""


def _extract_el_score(item: dict[str, Any], side: str) -> float | None:
    if side == "home":
        direct_keys = ("homeScore", "localScore", "homePts", "localPts", "local", "home")
    else:
        direct_keys = ("awayScore", "roadScore", "awayPts", "roadPts", "road", "away")

    for k in direct_keys:
        val = item.get(k)
        if val is not None and not isinstance(val, (dict, list)):
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
        if isinstance(val, dict):
            found = _find_first_num_in_obj(val, ("score", "points", "pts", "value", "total"))
            if found is not None:
                return found

    side_tokens = ("home", "local") if side == "home" else ("away", "road")
    for k, v in item.items():
        kl = k.lower()
        if any(t in kl for t in side_tokens) and ("score" in kl or "pts" in kl or "point" in kl):
            found = _find_first_num_in_obj(v, ("score", "points", "pts", "value", "total"))
            if found is not None:
                return found
    return None


def _parse_single_date_str(raw_val: Any) -> datetime | None:
    if raw_val is None:
        return None
    s = str(raw_val).strip()
    if not s or s.isdigit():
        return None

    iso_candidate = s.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso_candidate)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        pass

    m_iso = re.search(r"(\d{4}-\d{2}-\d{2})", s)
    if m_iso:
        try:
            return datetime.strptime(m_iso.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except Exception:
            pass

    m_mon = re.search(r"([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})", s)
    if m_mon:
        cleaned = m_mon.group(1).replace(",", "").strip()
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                return datetime.strptime(cleaned, fmt).replace(tzinfo=timezone.utc)
            except Exception:
                continue

    m_slash = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", s)
    if m_slash:
        part = m_slash.group(1)
        for fmt in ("%d/%m/%Y", "%m/%d/%Y"):
            try:
                return datetime.strptime(part, fmt).replace(tzinfo=timezone.utc)
            except Exception:
                continue

    return None


def _parse_el_datetime(item: dict[str, Any]) -> datetime | None:
    priority_keys = (
        "date",
        "startDate",
        "utcDate",
        "gamedate",
        "gameDate",
        "startTime",
        "time",
        "gameTime",
    )
    for key in priority_keys:
        dt = _parse_single_date_str(item.get(key))
        if dt is not None:
            return dt

    for key, val in item.items():
        if isinstance(val, str) and ("date" in key.lower() or "time" in key.lower()):
            dt = _parse_single_date_str(val)
            if dt is not None:
                return dt
    return None


def _parse_euroleague_official_games(
    cutoff_dt: datetime,
    start_dt_limit: datetime,
    seen_ids: set[str],
) -> list[dict[str, Any]]:
    """EuroLeague resmi ucundan tamamlanmis maclari ceker."""
    games: list[dict[str, Any]] = []
    season_year = cutoff_dt.year if cutoff_dt.month >= 8 else cutoff_dt.year - 1
    season_codes = [f"E{season_year}", f"E{season_year - 1}"]
    urls: list[str] = []
    for sc in season_codes:
        urls.append(f"https://api-live.euroleague.net/v2/competitions/E/seasons/{sc}/games")
        urls.append(f"https://api-live.euroleague.net/v3/competitions/E/seasons/{sc}/games")

    raw_games: list[dict[str, Any]] = []
    chosen_url = ""
    status_log: list[str] = []

    for url in urls:
        short_name = f"{url.split('/')[2]}:{url.split('seasons/')[1].split('/')[0]}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            code = resp.status_code
            if code != 200:
                status_log.append(f"{short_name}->HTTP{code}")
                continue
            payload = resp.json()
            items: list[dict[str, Any]] = []
            if isinstance(payload, list):
                items = [x for x in payload if isinstance(x, dict)]
            elif isinstance(payload, dict):
                for key in ("data", "games", "items", "Rows"):
                    if isinstance(payload.get(key), list):
                        items = [x for x in payload[key] if isinstance(x, dict)]
                        break
            status_log.append(f"{short_name}->200({len(items)})")
            if items:
                raw_games = items
                chosen_url = short_name
                break
        except Exception as exc:
            status_log.append(f"{short_name}->{type(exc).__name__}")
            continue

    played_count = 0
    in_range_count = 0
    debug_sample = ""
    parsed_dts: list[datetime] = []

    for item in raw_games:
        played = item.get("played")
        status_str = str(item.get("status") or "").lower()
        is_done = bool(played is True or status_str in {"result", "finished", "final", "completed"})
        if not is_done:
            continue
        played_count += 1

        game_code = str(item.get("gameCode") or item.get("identifier") or item.get("id") or item.get("code") or "").strip()
        if not game_code or game_code in seen_ids:
            continue

        home_name = _extract_el_team_name(item, "home")
        away_name = _extract_el_team_name(item, "away")
        home_pts = _extract_el_score(item, "home")
        away_pts = _extract_el_score(item, "away")

        if not debug_sample and (not home_name or not away_name or home_pts is None or away_pts is None):
            nested_keys = {k: type(v).__name__ for k, v in item.items() if isinstance(v, (dict, list))}
            debug_sample = f"h={home_name}|a={away_name}|hp={home_pts}|ap={away_pts}|nested={nested_keys}"

        if not home_name or not away_name or home_pts is None or away_pts is None:
            continue

        start_dt = _parse_el_datetime(item)
        if start_dt is None:
            continue
        parsed_dts.append(start_dt)

        if not (start_dt_limit <= start_dt <= cutoff_dt):
            continue
        in_range_count += 1

        seen_ids.add(game_code)
        games.append(
            {
                "league": "EUROLEAGUE",
                "match_id": f"EL_{game_code}",
                "home_name": home_name,
                "away_name": away_name,
                "home_pts": home_pts,
                "away_pts": away_pts,
                "home_h1": None,
                "away_h1": None,
                "start_dt": start_dt,
            }
        )

    minmax_info = ""
    if parsed_dts:
        minmax_info = f" | MinDt: {min(parsed_dts).date()} MaxDt: {max(parsed_dts).date()}"
    extra = f" | EksikAlan: {debug_sample}" if in_range_count == 0 and debug_sample else ""
    print(
        f"[EL-DEBUG] Kaynaklar: {' | '.join(status_log)} | Secilen: {chosen_url or 'yok'} | "
        f"Tamamlanan: {played_count} | Pencere ici: {in_range_count}{minmax_info}{extra}"
    )
    return games


def _fetch_completed_games(league: str, days_back: int = 30) -> list[dict[str, Any]]:
    cfg = LEAGUE_CONFIG.get(league)
    if not cfg:
        return []

    now_utc = datetime.now(timezone.utc)
    start_limit = now_utc - timedelta(days=days_back + 2)
    seen_ids: set[str] = set()
    games: list[dict[str, Any]] = []
    sport_paths: list[str] = list(cfg.get("sport_paths") or [])
    id_prefix = cfg["id_prefix"]
    half_periods = int(cfg.get("half_periods", 2))
    matched_path = ""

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
                    matched_path = sport_path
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

            home_h1 = _extract_first_half_points(home_c, half_periods=half_periods)
            away_h1 = _extract_first_half_points(away_c, half_periods=half_periods)

            start_date_str = str(ev.get("date") or "")
            try:
                start_dt = datetime.fromisoformat(start_date_str.replace("Z", "+00:00"))
            except Exception:
                start_dt = datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone.utc)

            seen_ids.add(ev_id)
            games.append(
                {
                    "league": league,
                    "match_id": f"{id_prefix}{ev_id}",
                    "home_name": home_name,
                    "away_name": away_name,
                    "home_pts": home_pts,
                    "away_pts": away_pts,
                    "home_h1": home_h1,
                    "away_h1": away_h1,
                    "start_dt": start_dt,
                }
            )

    if league == "EUROLEAGUE":
        if not games:
            games.extend(_parse_euroleague_official_games(now_utc, start_limit, seen_ids))
        print(f"[EL-DEBUG] ESPN yol: {matched_path or 'yok'} | Toplam EL mac: {len(games)}")

    games.sort(key=lambda g: g["start_dt"])
    return games


def _rest_adjustment(
    team_name: str,
    game_dt: datetime,
    last_game_dt_by_team: dict[str, datetime],
) -> tuple[float, float]:
    """Dinlenme gunune gore (sayi_duzeltmesi, guven_bonusu) dondurur."""
    prev_dt = last_game_dt_by_team.get(_norm_team(team_name))
    if prev_dt is None:
        return 0.0, 0.0

    hours_diff = max(0.0, (game_dt - prev_dt).total_seconds() / 3600.0)
    if hours_diff <= 28.0:
        return -2.2, -3.0
    if hours_diff >= 72.0:
        return 1.0, 2.0
    return 0.0, 0.0


def _build_prior_team_metrics(
    team_name: str,
    league: str,
    game_dt: datetime,
    history_by_team: dict[str, list[dict[str, float | None]]],
    last_game_dt_by_team: dict[str, datetime],
) -> dict[str, float]:
    cfg = LEAGUE_CONFIG[league]
    rows = history_by_team.get(_norm_team(team_name), [])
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
            "sample_size": float(len(rows)),
        }

    recent_15 = rows[-15:]
    n15 = float(len(recent_15))
    base_ppg = sum(float(r["for_pts"] or 0.0) for r in recent_15) / n15
    base_oppg = sum(float(r["against_pts"] or 0.0) for r in recent_15) / n15
    pace = sum(float(r["est_pace"] or cfg["prior_pace"]) for r in recent_15) / n15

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
        "sample_size": n15,
    }


def _qualifies_80_plus(item: dict[str, Any]) -> bool:
    code = str(item.get("selection_code", ""))
    edge = float(item.get("edge", 0.0))
    prob = float(item.get("model_prob", 0.0))
    score = int(item.get("score", 0))

    if score < 80:
        return False

    if score >= 90 and prob >= 0.82:
        return True

    if code == "HMS2":
        return edge >= 6.5 and prob >= 0.79
    if code == "MS2":
        return edge >= 8.5 and prob >= 0.81
    if code == "MS1":
        return edge >= 13.0 and prob >= 0.86
    if code == "HIY2":
        return edge >= 6.0 and prob >= 0.83
    if code in {"IY1", "IY2", "HMS1", "HIY1"}:
        return edge >= 7.5 and prob >= 0.86
    if code in {"ALT", "UST"}:
        return edge >= 8.0 and prob >= 0.81
    return False


def _evaluate_match_selections(
    home_m: dict[str, float],
    away_m: dict[str, float],
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    pace = max(
        float(cfg["min_pace"]),
        min(float(cfg["max_pace"]), (home_m["pace"] + away_m["pace"]) * 0.5),
    )
    base_rtg = (float(cfg["prior_ppg"]) / max(float(cfg["prior_pace"]), 50.0)) * 100.0
    rest_edge = float(home_m.get("rest_conf", 0.0)) - float(away_m.get("rest_conf", 0.0))

    hc = max(0.0, float(cfg["home_court_pts"]) + (rest_edge * 0.15))

    exp_home = (home_m["ortg"] * away_m["drtg"] / max(base_rtg, 50.0)) * (pace / 100.0) + hc
    exp_away = (away_m["ortg"] * home_m["drtg"] / max(base_rtg, 50.0)) * (pace / 100.0) - hc
    margin = exp_home - exp_away
    total = exp_home + exp_away

    h1_home_est = ((home_m.get("h1_ppg", exp_home * 0.49) + away_m.get("h1_oppg", exp_away * 0.49)) * 0.5) + (hc * 0.40)
    h1_away_est = ((away_m.get("h1_ppg", exp_away * 0.49) + home_m.get("h1_oppg", exp_home * 0.49)) * 0.5) - (hc * 0.40)
    exp_iy_margin = (h1_home_est - h1_away_est) * 0.65 + (margin * 0.52) * 0.35

    m_std = float(cfg["margin_std"])
    t_std = float(cfg["total_std"])
    form_edge = float(home_m.get("form_delta", 0.0)) - float(away_m.get("form_delta", 0.0))

    candidates: list[dict[str, Any]] = []

    abs_m = abs(margin)
    side_sign = 1.0 if margin >= 0 else -1.0
    ms_code = "MS1" if margin >= 0 else "MS2"
    ms_prob = _normal_cdf(max(abs_m, 0.5) / m_std)
    ms_bonus = (rest_edge * side_sign * 1.0) + max(-2.5, min(2.5, form_edge * side_sign * 0.3))
    ms_score = min(100, max(50, int(round(ms_prob * 100 + ms_bonus))))
    candidates.append(
        {
            "selection_code": ms_code,
            "line": None,
            "edge": abs_m,
            "model_prob": ms_prob,
            "score": ms_score,
        }
    )

    if margin >= 0:
        handicap_line = -math.floor(abs_m * 2.0) / 2.0
        if handicap_line == 0.0:
            handicap_line = -2.5
        edge_h = abs(margin + handicap_line)
        code_h = "HMS1"
    else:
        handicap_line = math.floor(abs_m * 2.0) / 2.0
        if handicap_line == 0.0:
            handicap_line = -2.5
        edge_h = abs(-margin + handicap_line)
        code_h = "HMS2"

    prob_h = _normal_cdf(max(edge_h, 0.5) / m_std)
    score_h = min(100, max(50, int(round(prob_h * 100 + form_edge * side_sign * 0.25))))
    candidates.append(
        {
            "selection_code": code_h,
            "line": handicap_line,
            "edge": edge_h,
            "model_prob": prob_h,
            "score": score_h,
        }
    )

    abs_iy_m = abs(exp_iy_margin)
    iy_code = "IY1" if exp_iy_margin >= 0 else "IY2"
    iy_prob = _normal_cdf(max(abs_iy_m, 0.5) / (m_std * 0.68))
    iy_score = min(100, max(50, int(round(iy_prob * 100))))
    candidates.append(
        {
            "selection_code": iy_code,
            "line": None,
            "edge": abs_iy_m,
            "model_prob": iy_prob,
            "score": iy_score,
        }
    )

    if exp_iy_margin >= 0:
        hiy_line = -math.floor(abs_iy_m * 2.0) / 2.0
        if hiy_line == 0.0:
            hiy_line = -1.5
        edge_hiy = abs(exp_iy_margin + hiy_line)
        code_hiy = "HIY1"
    else:
        hiy_line = math.floor(abs_iy_m * 2.0) / 2.0
        if hiy_line == 0.0:
            hiy_line = -1.5
        edge_hiy = abs(-exp_iy_margin + hiy_line)
        code_hiy = "HIY2"

    prob_hiy = _normal_cdf(max(edge_hiy, 0.5) / (m_std * 0.68))
    score_hiy = min(100, max(50, int(round(prob_hiy * 100))))
    candidates.append(
        {
            "selection_code": code_hiy,
            "line": hiy_line,
            "edge": edge_hiy,
            "model_prob": prob_hiy,
            "score": score_hiy,
        }
    )

    line_tot = round(total * 2.0) / 2.0
    diff_tot = abs(total - line_tot)
    tot_code = "UST" if total >= line_tot else "ALT"
    tot_prob = _normal_cdf(max(diff_tot, 0.5) / t_std)
    tot_score = min(100, max(50, int(round(tot_prob * 100))))
    candidates.append(
        {
            "selection_code": tot_code,
            "line": line_tot,
            "edge": diff_tot,
            "model_prob": tot_prob,
            "score": tot_score,
        }
    )

    qualified_80 = [c for c in candidates if _qualifies_80_plus(c)]
    qualified_80.sort(
        key=lambda x: (int(x["score"]), float(x["model_prob"]), float(x["edge"])),
        reverse=True,
    )

    non_80_sorted = sorted(
        [c for c in candidates if not _qualifies_80_plus(c)],
        key=lambda x: (
            1 if x["selection_code"] in {"HMS2", "HIY2", "MS1"} else 0,
            float(x["model_prob"]),
            float(x["edge"]),
        ),
        reverse=True,
    )
    best_fallback = dict(non_80_sorted[0])
    if int(best_fallback["score"]) >= 80:
        best_fallback["score"] = 79

    if qualified_80:
        chosen: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for item in qualified_80:
            key = f"{item['selection_code']}|{item['line']}"
            if key not in seen_keys:
                seen_keys.add(key)
                chosen.append(item)
        return chosen

    return [best_fallback]


def _selection_won(
    sel: dict[str, Any],
    home_pts: float,
    away_pts: float,
    home_h1: float | None = None,
    away_h1: float | None = None,
) -> bool | None:
    code = sel.get("selection_code", "")
    line = sel.get("line")
    margin = home_pts - away_pts
    total = home_pts + away_pts
    has_h1 = home_h1 is not None and away_h1 is not None
    h1_margin = (float(home_h1) - float(away_h1)) if has_h1 else (margin * 0.54)

    if code == "MS1":
        return margin > 0
    if code == "MS2":
        return margin < 0
    if code == "HMS1" and line is not None:
        return (margin + float(line)) > 0
    if code == "HMS2" and line is not None:
        return (-margin + float(line)) > 0
    if code == "UST" and line is not None:
        return total > float(line)
    if code == "ALT" and line is not None:
        return total < float(line)
    if code == "IY1":
        return h1_margin > 0
    if code == "IY2":
        return h1_margin < 0
    if code == "HIY1" and line is not None:
        return (h1_margin + float(line)) > 0
    if code == "HIY2" and line is not None:
        return (-h1_margin + float(line)) > 0
    if code == "IY_MS_1_1":
        return h1_margin > 0 and margin > 0
    if code == "IY_MS_2_2":
        return h1_margin < 0 and margin < 0
    return None


def _calc_pnl_for_odd(won: bool, stake: float, odd: float) -> float:
    return round(stake * (odd - 1.0), 2) if won else round(-stake, 2)


def _summarize_records(records: list[dict[str, Any]], stake: float) -> dict[str, Any]:
    total = len(records)
    wins = sum(1 for r in records if r["won"])
    losses = total - wins
    win_rate = (wins / total * 100.0) if total > 0 else 0.0
    pnl_market = sum(
        _calc_pnl_for_odd(r["won"], stake, DEFAULT_ODDS_BY_MARKET.get(r["code"], 1.70))
        for r in records
    )
    pnl_160 = sum(_calc_pnl_for_odd(r["won"], stake, 1.60) for r in records)
    pnl_170 = sum(_calc_pnl_for_odd(r["won"], stake, 1.70) for r in records)
    pnl_185 = sum(_calc_pnl_for_odd(r["won"], stake, 1.85) for r in records)
    return {
        "signals": total,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": round(win_rate, 1),
        "pnl_market": round(pnl_market, 2),
        "pnl_160": round(pnl_160, 2),
        "pnl_170": round(pnl_170, 2),
        "pnl_185": round(pnl_185, 2),
    }


def _print_block(title: str, records: list[dict[str, Any]], stake: float) -> None:
    s = _summarize_records(records, stake)
    print(f"\n--- {title} ---")
    print(f"Toplam Sinyal       : {s['signals']}")
    print(f"Kazanan / Kayip     : {s['wins']}W / {s['losses']}L")
    print(f"Basari Orani        : %{s['win_rate_pct']:.1f}")
    print(f"Simule K/Z (Pazar)  : {s['pnl_market']:+.2f} TL (MS/IY ~1.65x, Hnd/Alt-Ust ~1.82x)")
    print(f"Simule K/Z (@1.60x) : {s['pnl_160']:+.2f} TL (Basabas: %62.5)")
    print(f"Simule K/Z (@1.70x) : {s['pnl_170']:+.2f} TL (Basabas: %58.8)")
    print(f"Simule K/Z (@1.85x) : {s['pnl_185']:+.2f} TL (Basabas: %54.1)")


def _print_market_breakdown(records: list[dict[str, Any]], stake: float) -> None:
    print("\n--- Pazar Bazli Performans ---")
    codes = sorted({str(r["code"]) for r in records})
    for code in codes:
        sub = [r for r in records if r["code"] == code]
        w = sum(1 for r in sub if r["won"])
        l = len(sub) - w
        n = len(sub)
        rate = (w / n * 100.0) if n > 0 else 0.0
        pnl = sum(_calc_pnl_for_odd(r["won"], stake, DEFAULT_ODDS_BY_MARKET.get(code, 1.70)) for r in sub)
        print(f"{code:<10}: {n:>3} sinyal | {w:>3}W / {l:>3}L | Basari: %{rate:>5.1f} | Pazar K/Z: {pnl:>+8.2f} TL")


def _print_tier_breakdown(records: list[dict[str, Any]], stake: float) -> None:
    print("\n--- Guven Derecesine Gore Kirilim ---")
    tiers = [
        ("90+ Guven", 90),
        ("80+ Guven", 80),
        ("70+ Guven", 70),
    ]
    for label, threshold in tiers:
        sub = [r for r in records if int(r["score"]) >= threshold]
        w = sum(1 for r in sub if r["won"])
        l = len(sub) - w
        n = len(sub)
        rate = (w / n * 100.0) if n > 0 else 0.0
        pnl_real = sum(
            _calc_pnl_for_odd(r["won"], stake, DEFAULT_ODDS_BY_MARKET.get(r["code"], 1.70))
            for r in sub
        )
        pnl_165 = sum(_calc_pnl_for_odd(r["won"], stake, 1.65) for r in sub)
        print(
            f"{label:<11}: {n:>3} sinyal | {w:>3}W / {l:>3}L | "
            f"Basari: %{rate:>5.1f} | Pazar K/Z: {pnl_real:>+8.2f} TL | @1.65 K/Z: {pnl_165:>+8.2f} TL"
        )


def run_backtest(days_back: int = 30) -> dict[str, Any]:
    stake = _read_stake_from_settings("config/settings.yml")

    nba_games = _fetch_completed_games("NBA", days_back=days_back)
    el_games = _fetch_completed_games("EUROLEAGUE", days_back=days_back)
    all_games = sorted(nba_games + el_games, key=lambda g: g["start_dt"])

    history_by_league_team: dict[str, dict[str, list[dict[str, float | None]]]] = {
        "NBA": defaultdict(list),
        "EUROLEAGUE": defaultdict(list),
    }
    last_game_dt_by_league_team: dict[str, dict[str, datetime]] = {
        "NBA": {},
        "EUROLEAGUE": {},
    }
    records: list[dict[str, Any]] = []
    matches_with_signals = 0

    for g in all_games:
        league = g["league"]
        cfg = LEAGUE_CONFIG[league]
        home_name = g["home_name"]
        away_name = g["away_name"]
        home_pts = g["home_pts"]
        away_pts = g["away_pts"]
        home_h1 = g.get("home_h1")
        away_h1 = g.get("away_h1")
        game_dt = g["start_dt"]

        team_hist = history_by_league_team[league]
        last_dt_map = last_game_dt_by_league_team[league]

        home_m = _build_prior_team_metrics(home_name, league, game_dt, team_hist, last_dt_map)
        away_m = _build_prior_team_metrics(away_name, league, game_dt, team_hist, last_dt_map)

        chosen_sels = _evaluate_match_selections(home_m, away_m, cfg)
        if chosen_sels:
            matches_with_signals += 1

        for sel in chosen_sels:
            won_val = _selection_won(sel, home_pts, away_pts, home_h1=home_h1, away_h1=away_h1)
            if won_val is None:
                continue
            records.append(
                {
                    "league": league,
                    "match_id": g["match_id"],
                    "code": str(sel.get("selection_code", "")),
                    "score": int(sel.get("score", 0)),
                    "prob": float(sel.get("model_prob", 0.0)),
                    "won": bool(won_val),
                }
            )

        est_game_pace = max(
            float(cfg["min_pace"]),
            min(float(cfg["max_pace"]), (home_m["pace"] + away_m["pace"]) * 0.5),
        )
        total_pts = home_pts + away_pts
        actual_poss = total_pts / max(est_game_pace * 2.0, 1.0) * est_game_pace

        team_hist[_norm_team(home_name)].append(
            {
                "for_pts": home_pts,
                "against_pts": away_pts,
                "h1_for": float(home_h1) if home_h1 is not None else None,
                "h1_against": float(away_h1) if away_h1 is not None else None,
                "est_pace": actual_poss,
            }
        )
        team_hist[_norm_team(away_name)].append(
            {
                "for_pts": away_pts,
                "against_pts": home_pts,
                "h1_for": float(away_h1) if away_h1 is not None else None,
                "h1_against": float(home_h1) if home_h1 is not None else None,
                "est_pace": actual_poss,
            }
        )
        last_dt_map[_norm_team(home_name)] = game_dt
        last_dt_map[_norm_team(away_name)] = game_dt

    print(
        f"\n[BACKTEST] Son {days_back} gunde tamamlanmis "
        f"{len(nba_games)} NBA + {len(el_games)} EUROLEAGUE maci bulundu (Sinyalli mac: {matches_with_signals}/{len(all_games)}, Pay: {stake:.0f} TL)."
    )
    print("==========================================================")

    overall = _summarize_records(records, stake)
    _print_block("GENEL (NBA + EUROLEAGUE)", records, stake)
    _print_block("NBA", [r for r in records if r["league"] == "NBA"], stake)
    _print_block("EUROLEAGUE", [r for r in records if r["league"] == "EUROLEAGUE"], stake)
    _print_market_breakdown(records, stake)
    _print_tier_breakdown(records, stake)

    print("\n==========================================================")
    return {
        "nba_games": len(nba_games),
        "euroleague_games": len(el_games),
        "matches_with_signals": matches_with_signals,
        "overall": overall,
    }


if __name__ == "__main__":
    run_backtest(days_back=30)
