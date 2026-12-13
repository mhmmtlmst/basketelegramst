from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo
import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}


@dataclass
class TeamMetrics:
    efg_pct: float = 0.0
    tov_pct: float = 0.0
    orb_pct: float = 0.0
    ft_rate: float = 0.0


@dataclass
class MatchTeam:
    name: str
    side: str
    pace: float = 98.5
    ortg: float = 112.0
    drtg: float = 112.0
    rest_days: int = 2
    is_back_to_back: bool = False
    travel_km: float = 0.0
    metrics: TeamMetrics = field(default_factory=TeamMetrics)
    missing_players: list[Any] = field(default_factory=list)


@dataclass
class ScheduledMatch:
    match_id: str
    league: str
    home_team: MatchTeam
    away_team: MatchTeam
    start_time_utc: str
    kickoff_local: str
    target_window: str = "PRE_GAME"
    regulation_minutes: int = 48


def _parse_iso_utc(raw_dt: str | None, fallback: datetime) -> datetime:
    if not raw_dt:
        return fallback
    try:
        dt = datetime.fromisoformat(str(raw_dt).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return fallback


def fetch_nba_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[ScheduledMatch]:
    local_tz = ZoneInfo(tz_name)
    matches: list[ScheduledMatch] = []
    seen_ids: set[str] = set()

    for day_offset in (0, 1):
        d_str = (now_utc + timedelta(days=day_offset)).strftime("%Y%m%d")
        url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={d_str}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            events = resp.json().get("events", [])
        except Exception as exc:
            print(f"[NBA_ADAPTER] Skor tablosu alinamadi ({d_str}): {exc}")
            continue

        for ev in events:
            ev_id = str(ev.get("id") or "").strip()
            match_id = f"NBA_{ev_id}" if ev_id else ""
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
                    league="NBA",
                    home_team=MatchTeam(name=home_name, side="home"),
                    away_team=MatchTeam(name=away_name, side="away"),
                    start_time_utc=start_dt.isoformat(),
                    kickoff_local=kickoff_local,
                    target_window=target_window,
                    regulation_minutes=48,
                )
            )

    matches.sort(key=lambda m: m.start_time_utc)
    return matches
