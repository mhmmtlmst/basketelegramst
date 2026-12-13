from datetime import datetime, timedelta, timezone
import re
from typing import Any
from zoneinfo import ZoneInfo
import requests

from src.adapters.nba import MatchTeam, ScheduledMatch

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.euroleaguebasketball.net",
    "Referer": "https://www.euroleaguebasketball.net/",
}

EL_SPORT_PATHS = [
    "basketball/mens-euroleague/scoreboard",
    "basketball/euroleague/scoreboard",
]


def _parse_iso_utc(raw_dt: str | None, fallback: datetime) -> datetime:
    if not raw_dt:
        return fallback
    try:
        dt = datetime.fromisoformat(str(raw_dt).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return fallback


def _extract_str(obj: Any, keys_hint: tuple[str, ...]) -> str:
    if isinstance(obj, str) and obj.strip():
        return obj.strip()
    if isinstance(obj, dict):
        for k in keys_hint:
            if k in obj and isinstance(obj[k], str) and obj[k].strip():
                return obj[k].strip()
        for v in obj.values():
            if isinstance(v, (dict, list)):
                found = _extract_str(v, keys_hint)
                if found:
                    return found
    elif isinstance(obj, list):
        for v in obj:
            found = _extract_str(v, keys_hint)
            if found:
                return found
    return ""


def _parse_el_start_dt(item: dict[str, Any]) -> datetime | None:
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


def _fetch_el_official_upcoming(
    now_utc: datetime,
    local_tz: ZoneInfo,
    seen_ids: set[str],
) -> list[ScheduledMatch]:
    results: list[ScheduledMatch] = []
    season_year = now_utc.year if now_utc.month >= 8 else now_utc.year - 1
    urls = [
        f"https://api-live.euroleague.net/v2/competitions/E/seasons/E{season_year}/games",
        f"https://api-live.euroleague.net/v3/competitions/E/seasons/E{season_year}/games",
    ]

    raw_items: list[dict[str, Any]] = []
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
                raw_items = items
                break
        except Exception:
            continue

    upper_bound = now_utc + timedelta(days=2)
    for item in raw_items:
        played = item.get("played")
        status_str = str(item.get("status") or "").lower()
        if played is True or status_str in {"result", "finished", "final", "completed"}:
            continue

        game_code = str(
            item.get("gameCode") or item.get("identifier") or item.get("id") or item.get("code") or ""
        ).strip()
        match_id = f"EL_ESPN_{game_code}" if game_code else ""
        if not match_id or match_id in seen_ids:
            continue

        home_name = _extract_str(
            item.get("local") or item.get("home") or item,
            ("name", "clubName", "title", "code"),
        )
        away_name = _extract_str(
            item.get("road") or item.get("away") or item,
            ("name", "clubName", "title", "code"),
        )
        if not home_name or not away_name:
            continue

        start_dt = _parse_el_start_dt(item)
        if start_dt is None or not (now_utc - timedelta(hours=1) <= start_dt <= upper_bound):
            continue

        seen_ids.add(match_id)
        kickoff_local = start_dt.astimezone(local_tz).strftime("%d.%m.%Y %H:%M")
        target_window = "LIVE" if status_str in {"live", "inprogress", "in_progress"} else "PRE_GAME"

        results.append(
            ScheduledMatch(
                match_id=match_id,
                league="EUROLEAGUE",
                home_team=MatchTeam(name=home_name, side="home", pace=71.5, ortg=80.5, drtg=80.5),
                away_team=MatchTeam(name=away_name, side="away", pace=71.5, ortg=80.5, drtg=80.5),
                start_time_utc=start_dt.isoformat(),
                kickoff_local=kickoff_local,
                target_window=target_window,
                regulation_minutes=40,
            )
        )

    return results


def fetch_euroleague_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[ScheduledMatch]:
    local_tz = ZoneInfo(tz_name)
    matches: list[ScheduledMatch] = []
    seen_ids: set[str] = set()

    for day_offset in (0, 1):
        d_str = (now_utc + timedelta(days=day_offset)).strftime("%Y%m%d")
        day_events: list[dict[str, Any]] = []

        for sport_path in EL_SPORT_PATHS:
            url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_path}?dates={d_str}"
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
            ev_id = str(ev.get("id") or "").strip()
            match_id = f"EL_ESPN_{ev_id}" if ev_id else ""
            if not match_id or match_id in seen_ids:
                continue

            comps = ev.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]
            status_type = comp.get("status", {}).get("type", {})
            state_name = str(status_type.get("state") or "").lower()
            completed = bool(status_type.get("completed"))
            if completed or state_name == "post":
                continue

            start_dt = _parse_iso_utc(ev.get("date"), now_utc)
            if start_dt < now_utc - timedelta(hours=1):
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

            seen_ids.add(match_id)
            kickoff_local = start_dt.astimezone(local_tz).strftime("%d.%m.%Y %H:%M")
            target_window = "LIVE" if state_name == "in" else "PRE_GAME"

            matches.append(
                ScheduledMatch(
                    match_id=match_id,
                    league="EUROLEAGUE",
                    home_team=MatchTeam(name=home_name, side="home", pace=71.5, ortg=80.5, drtg=80.5),
                    away_team=MatchTeam(name=away_name, side="away", pace=71.5, ortg=80.5, drtg=80.5),
                    start_time_utc=start_dt.isoformat(),
                    kickoff_local=kickoff_local,
                    target_window=target_window,
                    regulation_minutes=40,
                )
            )

    if not matches:
        matches.extend(_fetch_el_official_upcoming(now_utc, local_tz, seen_ids))

    matches.sort(key=lambda m: m.start_time_utc)
    return matches
