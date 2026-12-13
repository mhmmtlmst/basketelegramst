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
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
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
        "sport_path": "basketball/nba/scoreboard",
        "id_prefix": "NBA_",
        "prior_ppg": 112.0,
        "prior_oppg": 112.0,
        "prior_pace": 98.5,
        "min_pace": 80.0,
        "max_pace": 115.0,
        "home_court_pts": 1.8,
        "margin_std": 11.5,
        "total_std": 12.0,
    },
    "EUROLEAGUE": {
        "sport_path": "basketball/mens-euroleague/scoreboard",
        "id_prefix": "EL_ESPN_",
        "prior_ppg": 80.5,
        "prior_oppg": 80.5,
        "prior_pace": 71.5,
        "min_pace": 60.0,
        "max_pace": 86.0,
        "home_court_pts": 2.2,
        "margin_std": 9.8,
        "total_std": 10.5,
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


def _fetch_completed_games(league: str, days_back: int = 30) -> list[dict[str, Any]]:
    cfg = LEAGUE_CONFIG.get(league)
    if not cfg:
        return []

    now_utc = datetime.now(timezone.utc)
    seen_ids: set[str] = set()
    games: list[dict[str, Any]] = []
    sport_path = cfg["sport_path"]
    id_prefix = cfg["id_prefix"]

    for offset in range(days_back, 0, -1):
        day = (now_utc - timedelta(days=offset)).strftime("%Y%m%d")
        url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_path}?dates={day}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            events = resp.json().get("events", [])
        except Exception:
            continue

        for ev in events:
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
                    "start_dt": start_dt,
                }
            )

    games.sort(key=lambda g: g["start_dt"])
    return games


def _build_prior_team_metrics(
    team_name: str,
    league: str,
    history_by_team: dict[str, list[dict[str, float]]],
) -> dict[str, float]:
    cfg = LEAGUE_CONFIG[league]
    rows = history_by_team.get(_norm_team(team_name), [])
    if len(rows) < 3:
        prior_ppg = float(cfg["prior_ppg"])
        prior_oppg = float(cfg["prior_oppg"])
        prior_pace = float(cfg["prior_pace"])
        return {
            "ppg": prior_ppg,
            "oppg": prior_oppg,
            "pace": prior_pace,
            "ortg": round((prior_ppg / max(prior_pace, 50.0)) * 100.0, 2),
            "drtg": round((prior_oppg / max(prior_pace, 50.0)) * 100.0, 2),
            "sample_size": float(len(rows)),
        }

    recent = rows[-15:]
    n = float(len(recent))
    ppg = sum(r["for_pts"] for r in recent) / n
    oppg = sum(r["against_pts"] for r in recent) / n
    pace = sum(r["est_pace"] for r in recent) / n
    ortg = (ppg / max(pace, 50.0)) * 100.0
    drtg = (oppg / max(pace, 50.0)) * 100.0

    return {
        "ppg": round(ppg, 2),
        "oppg": round(oppg, 2),
        "pace": round(pace, 2),
        "ortg": round(ortg, 2),
        "drtg": round(drtg, 2),
        "sample_size": n,
    }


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
    hc = float(cfg["home_court_pts"])

    exp_home = (home_m["ortg"] * away_m["drtg"] / max(base_rtg, 50.0)) * (pace / 100.0) + hc
    exp_away = (away_m["ortg"] * home_m["drtg"] / max(base_rtg, 50.0)) * (pace / 100.0) - hc
    margin = exp_home - exp_away
    total = exp_home + exp_away

    m_std = float(cfg["margin_std"])
    t_std = float(cfg["total_std"])

    candidates: list[dict[str, Any]] = []

    if abs(margin) >= 2.5:
        code = "MS1" if margin > 0 else "MS2"
        prob = _normal_cdf(abs(margin) / m_std)
        score = min(100, max(50, int(round(prob * 100))))
        candidates.append({"selection_code": code, "line": None, "model_prob": prob, "score": score})

        iy_code = "IY1" if margin > 0 else "IY2"
        iy_prob = _normal_cdf((abs(margin) * 0.55) / (m_std * 0.72))
        iy_score = min(100, max(50, int(round(iy_prob * 100))))
        candidates.append({"selection_code": iy_code, "line": None, "model_prob": iy_prob, "score": iy_score})

    line_tot = round(total * 2.0) / 2.0
    diff_tot = abs(total - line_tot)
    if diff_tot >= 1.5:
        tot_code = "UST" if total > line_tot else "ALT"
        tot_prob = _normal_cdf(diff_tot / t_std)
        tot_score = min(100, max(50, int(round(tot_prob * 100))))
        candidates.append({"selection_code": tot_code, "line": line_tot, "model_prob": tot_prob, "score": tot_score})

    # Gercekci filtre: model olasiligi en az %62, mac basina en guclu 2 secim
    filtered = [c for c in candidates if float(c["model_prob"]) >= 0.62]
    filtered.sort(key=lambda x: float(x["model_prob"]), reverse=True)
    return filtered[:2]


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


def _print_tier_breakdown(records: list[dict[str, Any]], stake: float) -> None:
    print("\n--- Guven Derecesine Gore Kirilim (Tum Ligler) ---")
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

    history_by_league_team: dict[str, dict[str, list[dict[str, float]]]] = {
        "NBA": defaultdict(list),
        "EUROLEAGUE": defaultdict(list),
    }
    records: list[dict[str, Any]] = []

    for g in all_games:
        league = g["league"]
        cfg = LEAGUE_CONFIG[league]
        home_name = g["home_name"]
        away_name = g["away_name"]
        home_pts = g["home_pts"]
        away_pts = g["away_pts"]
        team_hist = history_by_league_team[league]

        home_m = _build_prior_team_metrics(home_name, league, team_hist)
        away_m = _build_prior_team_metrics(away_name, league, team_hist)

        selected = _evaluate_match_selections(home_m, away_m, cfg)

        for sel in selected:
            won_val = _selection_won(sel, home_pts, away_pts)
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
                "est_pace": actual_poss,
            }
        )
        team_hist[_norm_team(away_name)].append(
            {
                "for_pts": away_pts,
                "against_pts": home_pts,
                "est_pace": actual_poss,
            }
        )

    print(
        f"\n[BACKTEST] Son {days_back} gunde tamamlanmis "
        f"{len(nba_games)} NBA + {len(el_games)} EUROLEAGUE maci bulundu (Pay: {stake:.0f} TL)."
    )
    print("==========================================================")

    overall = _summarize_records(records, stake)
    _print_block("GENEL (NBA + EUROLEAGUE)", records, stake)
    _print_block("NBA", [r for r in records if r["league"] == "NBA"], stake)
    _print_block("EUROLEAGUE", [r for r in records if r["league"] == "EUROLEAGUE"], stake)
    _print_tier_breakdown(records, stake)

    print("\n==========================================================")
    return {
        "nba_games": len(nba_games),
        "euroleague_games": len(el_games),
        "overall": overall,
    }


if __name__ == "__main__":
    run_backtest(days_back=30)
