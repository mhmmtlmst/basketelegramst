from datetime import datetime, timedelta
import re
from typing import Any
import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}

DEFAULT_ODDS_BY_CODE: dict[str, float] = {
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


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _fetch_final_scores_espn(league: str, target_dates: set[str]) -> dict[str, tuple[float, float]]:
    sport_path = (
        "basketball/nba/scoreboard"
        if league == "NBA"
        else "basketball/mens-euroleague/scoreboard"
    )
    results: dict[str, tuple[float, float]] = {}

    for d_str in sorted(target_dates):
        url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_path}?dates={d_str}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            events = resp.json().get("events", [])
        except Exception:
            continue

        for ev in events:
            ev_id = str(ev.get("id") or "")
            comps = ev.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]
            status_completed = bool(comp.get("status", {}).get("type", {}).get("completed"))
            if not status_completed:
                continue

            competitors = comp.get("competitors", [])
            home_c = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away_c = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home_c or not away_c:
                continue

            try:
                hs = float(home_c.get("score"))
                as_ = float(away_c.get("score"))
            except (TypeError, ValueError):
                continue

            if ev_id:
                results[f"NBA_{ev_id}"] = (hs, as_)
                results[f"EL_ESPN_{ev_id}"] = (hs, as_)
                results[ev_id] = (hs, as_)

            h_name = _norm(str(home_c.get("team", {}).get("displayName") or ""))
            a_name = _norm(str(away_c.get("team", {}).get("displayName") or ""))
            if h_name and a_name:
                results[f"{d_str}_{h_name}_{a_name}"] = (hs, as_)

    return results


def _selection_won(sel: dict[str, Any], home_pts: float, away_pts: float) -> bool | None:
    code = sel.get("selection_code", "")
    line = sel.get("line")
    margin = home_pts - away_pts
    total = home_pts + away_pts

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
        return margin > 0
    if code == "IY2":
        return margin < 0
    if code == "HIY1" and line is not None:
        return (margin * 0.5 + float(line)) > 0
    if code == "HIY2" and line is not None:
        return (-margin * 0.5 + float(line)) > 0
    if code == "IY_MS_1_1":
        return margin > 0
    if code == "IY_MS_2_2":
        return margin < 0
    return None


def _compute_tier_summary(records: list[tuple[int, str]]) -> dict[str, Any]:
    won = sum(1 for _, r in records if r == "WON")
    lost = sum(1 for _, r in records if r == "LOST")
    settled = won + lost
    rate = round((won / settled) * 100.0, 1) if settled > 0 else 0.0
    return {
        "won": won,
        "lost": lost,
        "settled": settled,
        "win_rate_pct": rate,
    }


def _estimate_signal_pnl_pct(sig: dict[str, Any], won: bool, base_stake_pct: float) -> float:
    tracking = sig.get("tracking", {})
    stake_pct = float(tracking.get("stake_pct") or (base_stake_pct * 100.0))
    sels = sig.get("selections", [])
    if not sels:
        return round(-stake_pct if not won else stake_pct * 0.70, 2)
    if not won:
        return round(-stake_pct, 2)
    avg_odd = sum(
        DEFAULT_ODDS_BY_CODE.get(str(s.get("selection_code", "")), 1.70)
        for s in sels
    ) / len(sels)
    return round(stake_pct * (avg_odd - 1.0), 2)


def settle_signals_and_update_stats(
    state: dict[str, Any],
    now_utc: datetime,
    total_cash: float = 30000.0,
    base_stake_pct: float = 0.02,
) -> dict[str, Any]:
    signals: dict[str, Any] = state.get("signals", {})
    open_items = [
        (k, v) for k, v in signals.items()
        if v.get("tracking", {}).get("result") == "OPEN"
    ]

    needed_dates: set[str] = set()
    for _, sig in open_items:
        start_iso = sig.get("start_time_utc")
        if start_iso:
            try:
                dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
                if dt < now_utc - timedelta(hours=3):
                    for delta in (-1, 0, 1):
                        needed_dates.add((dt + timedelta(days=delta)).strftime("%Y%m%d"))
            except Exception:
                pass

    scores_by_league: dict[str, dict[str, tuple[float, float]]] = {}
    if needed_dates:
        scores_by_league["NBA"] = _fetch_final_scores_espn("NBA", needed_dates)
        scores_by_league["EUROLEAGUE"] = _fetch_final_scores_espn("EUROLEAGUE", needed_dates)

    for _, sig in open_items:
        league = sig.get("league", "NBA")
        match_id = sig.get("match_id", "")
        raw_id = match_id.replace("NBA_", "").replace("EL_ESPN_", "")
        league_scores = scores_by_league.get(league, {})

        pair = league_scores.get(match_id) or league_scores.get(raw_id)
        if not pair and sig.get("start_time_utc"):
            try:
                dt = datetime.fromisoformat(sig["start_time_utc"].replace("Z", "+00:00"))
                h_n = _norm(str(sig.get("home_name", "")))
                a_n = _norm(str(sig.get("away_name", "")))
                for delta in (-1, 0, 1):
                    key = f"{(dt + timedelta(days=delta)).strftime('%Y%m%d')}_{h_n}_{a_n}"
                    if key in league_scores:
                        pair = league_scores[key]
                        break
            except Exception:
                pass

        if not pair:
            continue

        home_pts, away_pts = pair
        sels = sig.get("selections", [])
        verdicts = [_selection_won(s, home_pts, away_pts) for s in sels]
        valid_verdicts = [v for v in verdicts if v is not None]
        if not valid_verdicts:
            continue

        won_all = all(valid_verdicts)
        sig["tracking"]["result"] = "WON" if won_all else "LOST"
        sig["tracking"]["settled_at_utc"] = now_utc.isoformat()
        sig["tracking"]["final_score"] = f"{int(home_pts)}-{int(away_pts)}"
        sig["tracking"]["pnl_pct"] = _estimate_signal_pnl_pct(sig, won_all, base_stake_pct)

    latest_by_match: dict[str, dict[str, Any]] = {}
    for sig_key, sig in signals.items():
        m_key = str(sig.get("match_id") or sig_key.split("|", 1)[0])
        res = sig.get("tracking", {}).get("result")
        if res not in ("WON", "LOST"):
            continue

        prev = latest_by_match.get(m_key)
        if prev is None:
            latest_by_match[m_key] = sig
        else:
            prev_ts = str(prev.get("tracking", {}).get("settled_at_utc") or prev.get("last_sent_at_utc") or "")
            curr_ts = str(sig.get("tracking", {}).get("settled_at_utc") or sig.get("last_sent_at_utc") or "")
            if curr_ts >= prev_ts:
                latest_by_match[m_key] = sig

    match_outcomes: list[tuple[int, str]] = []
    total_pnl_pct = 0.0
    for sig in latest_by_match.values():
        res = str(sig.get("tracking", {}).get("result"))
        sels = sig.get("selections", [])
        max_score = max((int(s.get("score", 0)) for s in sels), default=0)
        match_outcomes.append((max_score, res))

        tr = sig.get("tracking", {})
        if "pnl_pct" in tr and tr["pnl_pct"] is not None:
            total_pnl_pct += float(tr["pnl_pct"])
        else:
            total_pnl_pct += _estimate_signal_pnl_pct(sig, res == "WON", base_stake_pct)

    overall = _compute_tier_summary(match_outcomes)
    by_conf = {
        "90_plus": _compute_tier_summary([(sc, r) for sc, r in match_outcomes if sc >= 90]),
        "80_plus": _compute_tier_summary([(sc, r) for sc, r in match_outcomes if sc >= 80]),
        "70_plus": _compute_tier_summary([(sc, r) for sc, r in match_outcomes if sc >= 70]),
    }

    effective_cash = round(total_cash * (1.0 + (total_pnl_pct / 100.0)), 2)
    stats = {
        "won": overall["won"],
        "lost": overall["lost"],
        "settled": overall["settled"],
        "win_rate_pct": overall["win_rate_pct"],
        "stake_pct": round(base_stake_pct * 100.0, 2),
        "bankroll_delta_pct": round(total_pnl_pct, 2),
        "effective_cash": effective_cash,
        "by_confidence": by_conf,
    }
    state["stats"] = stats
    return stats
