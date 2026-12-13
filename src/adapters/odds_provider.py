from datetime import datetime, timezone
import os
import re
import requests
from src.schemas import OddsQuote


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _match_team(api_name: str, target_name: str) -> bool:
    a, b = _norm(api_name), _norm(target_name)
    return a == b or a in b or b in a


def fetch_odds_events(sport_key: str) -> list[dict]:
    api_key = os.getenv("ODDS_API_KEY", "").strip()
    if not api_key:
        print(f"[ODDS] ODDS_API_KEY tanimli degil, {sport_key} oranlari atlandi.")
        return []

    url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds"
    params = {
        "apiKey": api_key,
        "regions": "eu",
        "markets": "h2h,spreads,totals,h2h_h1,spreads_h1",
        "oddsFormat": "decimal",
    }
    try:
        resp = requests.get(url, params=params, timeout=20)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        print(f"[ODDS] {sport_key} oran cekme hatasi: {exc}")
        return []


def extract_quotes_for_match(
    events: list[dict],
    home_name: str,
    away_name: str,
    start_time_utc: datetime,
) -> list[OddsQuote]:
    matched_event = None
    for ev in events:
        ev_home = ev.get("home_team", "")
        ev_away = ev.get("away_team", "")
        if _match_team(ev_home, home_name) and _match_team(ev_away, away_name):
            try:
                ev_time = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
                if abs((ev_time - start_time_utc).total_seconds()) <= 12 * 3600:
                    matched_event = ev
                    break
            except Exception:
                matched_event = ev
                break

    if not matched_event:
        return []

    best_quotes: dict[str, OddsQuote] = {}
    for bookmaker in matched_event.get("bookmakers", []):
        for market in bookmaker.get("markets", []):
            mkey = market.get("key")
            outcomes = market.get("outcomes", [])
            for out in outcomes:
                oname = out.get("name", "")
                price = float(out.get("price", 0.0))
                point = out.get("point")
                if price <= 1.01:
                    continue

                code = None
                line = float(point) if point is not None else None

                if mkey == "h2h":
                    if _match_team(oname, home_name):
                        code = "MS1"
                    elif _match_team(oname, away_name):
                        code = "MS2"
                elif mkey == "h2h_h1":
                    if _match_team(oname, home_name):
                        code = "IY1"
                    elif _match_team(oname, away_name):
                        code = "IY2"
                elif mkey == "spreads" and line is not None:
                    if _match_team(oname, home_name):
                        code = "HMS1"
                    elif _match_team(oname, away_name):
                        code = "HMS2"
                elif mkey == "spreads_h1" and line is not None:
                    if _match_team(oname, home_name):
                        code = "HIY1"
                    elif _match_team(oname, away_name):
                        code = "HIY2"
                elif mkey == "totals" and line is not None:
                    if oname.lower() == "over":
                        code = "UST"
                    elif oname.lower() == "under":
                        code = "ALT"

                if code and (code not in best_quotes or price > best_quotes[code].odds):
                    best_quotes[code] = OddsQuote(selection_code=code, odds=price, line=line)

    # Eger hem IY1 hem MS1 varsa sentetik adil IY/MS oran kontrolu yerine piyasa varsa onu kullanir; yoksa sadece gercek oranlari dondurur
    return list(best_quotes.values())
