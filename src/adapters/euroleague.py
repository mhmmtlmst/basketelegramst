from datetime import datetime, timedelta, timezone
import re
from typing import Any
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
import requests

from src.schemas import MatchRecord, TeamMetrics, TeamState
from src.window_filter import classify_match_window

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.euroleaguebasketball.net",
    "Referer": "https://www.euroleaguebasketball.net/",
}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _metrics_from_el_ppg(ppg: float, oppg: float) -> TeamMetrics:
    # 40 dakikalik EuroLeague icin ~71.5 tempo ve ~161 toplam sayi baz alinir
    combined_pts = max(125.0, ppg + oppg)
    pace = round(max(65.0, min(78.0, 71.5 + (combined_pts - 161.0) * 0.12)), 2)
    ortg = (ppg / pace) * 100.0
    drtg = (oppg / pace) * 100.0
    return TeamMetrics(
        pace=pace,
        ortg=round(ortg, 2),
        drtg=round(drtg, 2),
        first_half_net_rtg=round((ortg - drtg) * 0.85, 2),
    )


def _default_el_metrics() -> TeamMetrics:
    return _metrics_from_el_ppg(80.5, 80.5)


def _candidate_el_seasons(now_utc: datetime) -> list[str]:
    y = now_utc.year
    if now_utc.month >= 8:
        return [f"E{y}", f"E{y - 1}"]
    return [f"E{y - 1}", f"E{y}"]


def _parse_el_datetime(date_str: str, time_str: str) -> datetime | None:
    raw = f"{date_str} {time_str}".strip()
    for fmt in ("%b %d, %Y %H:%M", "%d %b %Y %H:%M", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"):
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


def _fetch_from_el_xml(now_utc: datetime, tz_name: str) -> list[MatchRecord]:
    local_tz = ZoneInfo(tz_name)
    for season_code in _candidate_el_seasons(now_utc):
        url = f"https://api-live.euroleague.net/v1/schedules?seasonCode={season_code}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
        except Exception as exc:
            print(f"[EUROLEAGUE] XML ({season_code}) hatasi: {exc}")
            continue

        items = root.findall(".//item")
        if not items:
            continue

        team_pf: dict[str, list[float]] = {}
        team_pa: dict[str, list[float]] = {}
        games: list[dict[str, Any]] = []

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
        for code, pf_list in team_pf.items():
            pa_list = team_pa.get(code, pf_list)
            metrics_map[code] = _metrics_from_el_ppg(
                sum(pf_list) / len(pf_list),
                sum(pa_list) / len(pa_list),
            )

        records: list[MatchRecord] = []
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
            h_metrics = metrics_map.get(h_code) or _default_el_metrics()
            a_metrics = metrics_map.get(a_code) or _default_el_metrics()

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
            print(f"[EUROLEAGUE] XML {season_code} ile {len(records)} mac bulundu.")
            return records
    return []


def _fetch_from_el_official_json(now_utc: datetime, tz_name: str) -> list[MatchRecord]:
    local_tz = ZoneInfo(tz_name)
    for season_code in _candidate_el_seasons(now_utc):
        url = f"https://api-live.euroleague.net/v2/competitions/E/seasons/{season_code}/games"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            items = payload if isinstance(payload, list) else payload.get("data") or payload.get("games") or []
            if not isinstance(items, list) or not items:
                continue
        except Exception:
            continue

        team_pf: dict[str, list[float]] = {}
        team_pa: dict[str, list[float]] = {}
        parsed_rows: list[dict[str, Any]] = []

        for item in items:
            if not isinstance(item, dict):
                continue
            h_name = _find_first_str(item.get("local") or item.get("home") or item, ("name", "clubName", "title", "code"))
            a_name = _find_first_str(item.get("road") or item.get("away") or item, ("name", "clubName", "title", "code"))
            h_code = _norm(h_name).upper()
            a_code = _norm(a_name).upper()
            is_played = bool(item.get("played") is True)
            hp = _find_first_num(item.get("local") or item.get("home") or item, ("score", "points", "pts"))
            ap = _find_first_num(item.get("road") or item.get("away") or item, ("score", "points", "pts"))

            if is_played and h_code and a_code and hp is not None and ap is not None:
                team_pf.setdefault(h_code, []).append(hp)
                team_pa.setdefault(h_code, []).append(ap)
                team_pf.setdefault(a_code, []).append(ap)
                team_pa.setdefault(a_code, []).append(hp)

            if not is_played and h_name and a_name:
                raw_dt = str(item.get("date") or item.get("startDate") or "").strip()
                g_dt = _parse_el_datetime(raw_dt, "")
                if g_dt is not None:
                    win = classify_match_window(g_dt, now_utc, tz_name)
                    if win is not None:
                        parsed_rows.append(
                            {
                                "game_code": str(item.get("gameCode") or item.get("id") or ""),
                                "h_name": h_name,
                                "a_name": a_name,
                                "h_code": h_code,
                                "a_code": a_code,
                                "g_dt": g_dt,
                                "win": win,
                            }
                        )

        if not parsed_rows:
            continue

        metrics_map: dict[str, TeamMetrics] = {}
        for code, pf_list in team_pf.items():
            pa_list = team_pa.get(code, pf_list)
            metrics_map[code] = _metrics_from_el_ppg(sum(pf_list) / len(pf_list), sum(pa_list) / len(pa_list))

        records: list[MatchRecord] = []
        for row in parsed_rows:
            g_dt = row["g_dt"]
            local_str = g_dt.astimezone(local_tz).strftime("%Y-%m-%d %H:%M")
            records.append(
                MatchRecord(
                    match_id=f"EL_{season_code}_{row['game_code'] or g_dt.strftime('%Y%m%d%H%M')}",
                    league="EUROLEAGUE",
                    season=season_code,
                    start_time_utc=g_dt.isoformat(),
                    kickoff_local=local_str,
                    target_window=row["win"],
                    regulation_minutes=40,
                    home_team=TeamState(
                        team_id=f"EL_{row['h_code']}",
                        name=row["h_name"],
                        side="1",
                        metrics=metrics_map.get(row["h_code"]) or _default_el_metrics(),
                    ),
                    away_team=TeamState(
                        team_id=f"EL_{row['a_code']}",
                        name=row["a_name"],
                        side="2",
                        metrics=metrics_map.get(row["a_code"]) or _default_el_metrics(),
                    ),
                )
            )
        if records:
            print(f"[EUROLEAGUE] Official JSON {season_code} ile {len(records)} mac bulundu.")
            return records
    return []


def _fetch_from_espn_el_fallback(now_utc: datetime, tz_name: str) -> list[MatchRecord]:
    local_tz = ZoneInfo(tz_name)
    base_date = now_utc.astimezone(local_tz).date()
    dates = [
        (base_date - timedelta(days=1)).strftime("%Y%m%d"),
        base_date.strftime("%Y%m%d"),
        (base_date + timedelta(days=1)).strftime("%Y%m%d"),
        (base_date + timedelta(days=2)).strftime("%Y%m%d"),
    ]
    seen: set[str] = set()
    records: list[MatchRecord] = []

    for d_str in dates:
        url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/mens-euroleague/scoreboard?dates={d_str}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            events = resp.json().get("events", [])
        except Exception:
            continue

        for ev in events:
            ev_id = str(ev.get("id") or "")
            if not ev_id or ev_id in seen:
                continue
            seen.add(ev_id)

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
            h_abbr = str(h_team.get("abbreviation") or _norm(home_name)).strip().upper()
            a_abbr = str(a_team.get("abbreviation") or _norm(away_name)).strip().upper()

            local_str = g_dt.astimezone(local_tz).strftime("%Y-%m-%d %H:%M")
            records.append(
                MatchRecord(
                    match_id=f"EL_ESPN_{ev_id}",
                    league="EUROLEAGUE",
                    season="E2026",
                    start_time_utc=g_dt.isoformat(),
                    kickoff_local=local_str,
                    target_window=win,
                    regulation_minutes=40,
                    home_team=TeamState(
                        team_id=f"EL_{h_abbr}",
                        name=home_name,
                        side="1",
                        metrics=_default_el_metrics(),
                    ),
                    away_team=TeamState(
                        team_id=f"EL_{a_abbr}",
                        name=away_name,
                        side="2",
                        metrics=_default_el_metrics(),
                    ),
                )
            )

    if records:
        print(f"[EUROLEAGUE] ESPN fallback ile {len(records)} mac bulundu.")
    return records


def fetch_euroleague_matches(now_utc: datetime, tz_name: str = "Europe/Istanbul") -> list[MatchRecord]:
    records = _fetch_from_el_xml(now_utc, tz_name)
    if not records:
        records = _fetch_from_el_official_json(now_utc, tz_name)
    if not records:
        records = _fetch_from_espn_el_fallback(now_utc, tz_name)
    print(f"[EUROLEAGUE] Analize hazir mac sayisi: {len(records)}")
    return records
