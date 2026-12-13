from datetime import datetime, timedelta
import re
from typing import Any
import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}

FIRST_HALF_CODES = {"IY1", "IY2", "HIY1", "HIY2", "IY_MS_1_1", "IY_MS_2_2"}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _extract_first_half_score(comp_team: dict[str, Any], half_periods: int = 2) -> float | None:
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


def _fetch_final_scores_espn(
    league: str,
    target_dates: set[str],
) -> dict[str, dict[str, float | None]]:
    sport_path = (
        "basketball/nba/scoreboard"
        if league == "NBA"
        else "basketball/mens-euroleague/scoreboard"
    )
    results: dict[str, dict[str, float | None]] = {}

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

            h1_home = _extract_first_half_score(home_c, half_periods=2)
            h1_away = _extract_first_half_score(away_c, half_periods=2)

            payload: dict[str, float | None] = {
                "home_pts": hs,
                "away_pts": as_,
                "home_h1": h1_home,
                "away_h1": h1_away,
            }

            if ev_id:
                results[f"NBA_{ev_id}"] = payload
                results[f"EL_ESPN_{ev_id}"] = payload
                results[ev_id] = payload

            h_name = _norm(str(home_c.get("team", {}).get("displayName") or ""))
            a_name = _norm(str(away_c.get("team", {}).get("displayName") or ""))
            if h_name and a_name:
                results[f"{d_str}_{h_name}_{a_name}"] = payload

    return results


def _selection_won(sel: dict[str, Any], score_data: dict[str, float | None]) -> bool | None:
    code = sel.get("selection_code", "")
    line = sel.get("line")
    home_pts = score_data.get("home_pts")
    away_pts = score_data.get("away_pts")
    if home_pts is None or away_pts is None:
        return None

    margin = float(home_pts) - float(away_pts)
    total = float(home_pts) + float(away_pts)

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

    home_h1 = score_data.get("home_h1")
    away_h1 = score_data.get("away_h1")
    if home_h1 is None or away_h1 is None:
        return None

    h1_margin = float(home_h1) - float(away_h1)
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


def _compute_signal_bankroll_delta_pct(sig: dict[str, Any], won: bool, base_stake_pct: float) -> float:
    tracking = sig.get("tracking", {})
    stake_pct = float(tracking.get("stake_pct") or (base_stake_pct * 100.0))
    return round(stake_pct if won else -stake_pct, 2)


def settle_signals_and_update_stats(
    state: dict[str, Any],
    now_utc: datetime,
    total_cash: float = 30000.0,
    base_stake_pct: float = 0.02,
) -> dict[str, Any]:
    signals: dict[str, Any] = state.get("signals", {})
    open_items = [
        (k, v)
        for k, v in signals.items()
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

    scores_by_league: dict[str, dict[str, dict[str, float | None]]] = {}
    if needed_dates:
        scores_by_league["NBA"] = _fetch_final_scores_espn("NBA", needed_dates)
        scores_by_league["EUROLEAGUE"] = _fetch_final_scores_espn("EUROLEAGUE", needed_dates)

    for _, sig in open_items:
        league = sig.get("league", "NBA")
        match_id = sig.get("match_id", "")
        raw_id = match_id.replace("NBA_", "").replace("EL_ESPN_", "")
        league_scores = scores_by_league.get(league, {})

        score_data = league_scores.get(match_id) or league_scores.get(raw_id)
        if not score_data and sig.get("start_time_utc"):
            try:
                dt = datetime.fromisoformat(sig["start_time_utc"].replace("Z", "+00:00"))
                h_n = _norm(str(sig.get("home_name", "")))
                a_n = _norm(str(sig.get("away_name", "")))
                for delta in (-1, 0, 1):
                    key = f"{(dt + timedelta(days=delta)).strftime('%Y%m%d')}_{h_n}_{a_n}"
                    if key in league_scores:
                        score_data = league_scores[key]
                        break
            except Exception:
                pass

        if not score_data:
            continue

        home_pts = score_data.get("home_pts")
        away_pts = score_data.get("away_pts")
        if home_pts is None or away_pts is None:
            continue

        sels = sig.get("selections", [])
        if not sels:
            continue

        has_missing_h1_market = any(
            str(s.get("selection_code", "")) in FIRST_HALF_CODES
            and (score_data.get("home_h1") is None or score_data.get("away_h1") is None)
            for s in sels
        )
        if has_missing_h1_market:
            continue

        verdicts: list[bool] = []
        for s in sels:
            w = _selection_won(s, score_data)
            s["won"] = w
            if w is not None:
                verdicts.append(bool(w))

        if len(verdicts) != len(sels) or not verdicts:
            continue

        won_all = all(verdicts)
        sig["tracking"]["result"] = "WON" if won_all else "LOST"
        sig["tracking"]["settled_at_utc"] = now_utc.isoformat()
        sig["tracking"]["final_score"] = f"{int(home_pts)}-{int(away_pts)}"
        sig["tracking"]["bankroll_delta_pct"] = _compute_signal_bankroll_delta_pct(
            sig,
            won_all,
            base_stake_pct,
        )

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
    selection_outcomes: list[tuple[int, str]] = []
    total_bankroll_delta_pct = 0.0

    for sig in latest_by_match.values():
        res = str(sig.get("tracking", {}).get("result"))
        sels = sig.get("selections", [])
        max_score = max((int(s.get("score", 0)) for s in sels), default=0)
        match_outcomes.append((max_score, res))

        for s in sels:
            sc = int(s.get("score", max_score))
            if "won" in s and s["won"] is not None:
                selection_outcomes.append((sc, "WON" if bool(s["won"]) else "LOST"))
            else:
                selection_outcomes.append((sc, res))

        tr = sig.get("tracking", {})
        if "bankroll_delta_pct" in tr and tr["bankroll_delta_pct"] is not None:
            total_bankroll_delta_pct += float(tr["bankroll_delta_pct"])
        else:
            total_bankroll_delta_pct += _compute_signal_bankroll_delta_pct(
                sig,
                res == "WON",
                base_stake_pct,
            )

    overall = _compute_tier_summary(match_outcomes)
    selection_summary = _compute_tier_summary(selection_outcomes)
    by_conf = {
        "90_plus": _compute_tier_summary([(sc, r) for sc, r in match_outcomes if sc >= 90]),
        "80_plus": _compute_tier_summary([(sc, r) for sc, r in match_outcomes if sc >= 80]),
        "70_plus": _compute_tier_summary([(sc, r) for sc, r in match_outcomes if sc >= 70]),
    }

    effective_cash = round(total_cash * (1.0 + (total_bankroll_delta_pct / 100.0)), 2)
    stats = {
        "won": overall["won"],
        "lost": overall["lost"],
        "settled": overall["settled"],
        "win_rate_pct": overall["win_rate_pct"],
        "selection_stats": selection_summary,
        "stake_pct": round(base_stake_pct * 100.0, 2),
        "bankroll_delta_pct": round(total_bankroll_delta_pct, 2),
        "effective_cash": effective_cash,
        "by_confidence": by_conf,
    }
    state["stats"] = stats
    return stats
