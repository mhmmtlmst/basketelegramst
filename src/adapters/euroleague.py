from datetime import datetime, timezone
import re
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
import requests

from src.schemas import MatchRecord, TeamMetrics, TeamState
from src.window_filter import classify_match_window

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "*/*",
}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _default_el_metrics() -> TeamMetrics:
    return TeamMetrics(
        pace=71.0,
        ortg=112.0,
        drtg=111.5,
        first_half_net_rtg=0.0,
    )


def _candidate_el_seasons(now_utc: datetime) -> list[str]:
    y = now_utc.year
    # Ornegin Aralik 2026 -> E2026 ve E2025 denenir
    if now_utc.month >= 9:
        return [f"E{y}", f"E{y - 1}"]
    return [f"E{y - 1}", f"E{y}"]


def _fetch_el_xml_schedule_and_metrics(season_code: str) -> tuple[list[dict], dict[str, TeamMetrics]]:
    """EuroLeague resmi XML fikstur kaynagindan oynanmis maclardan takim gucunu ve gelecek fiksturu cikarir."""
    url = f"https://api-live.euroleague.net/v1/schedules?seasonCode={season_code}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=25)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
    except Exception as exc:
        print(f"[EUROLEAGUE] XML fikstur ({season_code}) hatasi: {exc}")
        return [], {}

    items = root.findall(".//item")
    if not items:
        return [], {}

    team_pf: dict[str, list[float]] = {}
    team_pa: dict[str, list[float]] = {}
    games: list[dict] = []

    for it in items:
        date_txt = (it.findtext("date") or "").strip()
        time_txt = (it.findtext("startime") or it.findtext("time") or "20:00").strip()
        h_name = (it.findtext("hometeam") or "").strip()
        a_name = (it.findtext("awayteam") or "").strip()
        h_code = (it.findtext("homecode") or _norm(h_name)).strip().upper()
        a_code = (it.findtext("awaycode") or _norm(a_name)).strip().upper()
        g_code = (it.findtext("gamecode") or "").strip()
        played = (it.findtext("played") or "").strip().lower() == "true"

        h_score_txt = (it.findtext("homescore") or "").strip()
        a_score_txt = (it.findtext("awayscore") or "").strip()
        if played and h_score_txt.isdigit() and a_score_txt.isdigit():
            hs, as_ = float(h_score_txt), float(a_score_txt)
            team_pf.setdefault(h_code, []).append(hs)
            team_pa.setdefault(h_code, []).append(as_)
            team_pf.setdefault(a_code, []).append(as_)
            team_pa.setdefault(a_code, []).append(hs)

        games.append(
            {
                "date": date_txt,
                "time": time_txt,
                "home_name": h_name,
                "away_name": a_name,
                "home_code": h_code,
                "away_code": a_code,
                "game_code": g_code,
                "played": played,
            }
        )

    metrics_map: dict[str, TeamMetrics] = {}
    pace = 71.0
    for code, pf_list in team_pf.items():
        pa_list = team_pa.get(code, pf_list)
        avg_pf = sum(pf_list) / len(pf_list)
        avg_pa = sum(pa_list) / len(pa_list)
        ortg = (avg_pf / pace) * 100.0
        drtg = (avg_pa / pace) * 100.0
        metrics_map[code] = TeamMetrics(
            pace=pace,
            ortg=round(ortg, 2),
            drtg=round(drtg, 2),
            first_half_net_rtg=round((ortg - drtg) * 0.85, 2),
        )

    print(f"[EUROLEAGUE] {season_code} XML kaynagindan {len(games)} mac, {len(metrics_map)} takim profili cikarildi.")
    return games, metrics_map


def _parse_el_datetime(date_str: str, time_str: str) -> datetime | None:
    # Ornek formatlar: "Dec 14, 2026" + "20:30" veya ISO
    raw = f"{date_str} {time_str}".strip()
    for fmt in ("%b %d, %Y %H:%M", "%d %b %Y %H:%M", "%Y-%m-%d %H:%M"):
        try:
            dt_cet = datetime.strptime(raw, fmt).replace(tzinfo=ZoneInfo("Europe/Berlin"))
            return dt_cet.astimezone(timezone.utc)
        except Exception:
            continue
    try:
        dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def fetch_euroleague_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[MatchRecord]:
    local_tz = ZoneInfo(tz_name)
    records: list[MatchRecord] = []

    for season_code in _candidate_el_seasons(now_utc):
        games, team_metrics = _fetch_el_xml_schedule_and_metrics(season_code)
        if not games:
            continue

        for g in games:
            if g["played"]:
                continue
            g_dt = _parse_el_datetime(g["date"], g["time"])
            if g_dt is None:
                continue

            win = classify_match_window(g_dt, now_utc, tz_name)
            if win is None:
                continue

            h_code = g["home_code"]
            a_code = g["away_code"]
            h_metrics = team_metrics.get(h_code) or _default_el_metrics()
            a_metrics = team_metrics.get(a_code) or _default_el_metrics()

            local_str = g_dt.astimezone(local_tz).strftime("%Y-%m-%d %H:%M")
            records.append(
                MatchRecord(
                    match_id=f"EL_{season_code}_{g['game_code'] or g_dt.strftime('%Y%m%d%H%M')}",
                    league="EUROLEAGUE",
                    season=season_code,
                    start_time_utc=g_dt.isoformat(),
                    kickoff_local=local_str,
                    target_window=win,
                    regulation_minutes=40,
                    home_team=TeamState(
                        team_id=f"EL_{h_code}",
                        name=g["home_name"] or h_code,
                        side="1",
                        metrics=h_metrics,
                    ),
                    away_team=TeamState(
                        team_id=f"EL_{a_code}",
                        name=g["away_name"] or a_code,
                        side="2",
                        metrics=a_metrics,
                    ),
                )
            )
        if records:
            break

    print(f"[EUROLEAGUE] Analize hazir mac sayisi: {len(records)}")
    return records
