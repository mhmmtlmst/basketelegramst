from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import yaml

from src.engine.filters import filter_selections
from src.engine.live_metrics import (
    LEAGUE_PRIOR_CONFIG,
    _estimate_game_possessions,
    build_backtest_aligned_team_metrics,
    fetch_completed_history_games,
    norm_team,
)
from src.engine.markets import ScoredSelection, evaluate_all_markets
from src.engine.projection import TeamInput, build_projection


def _eval_single_selection(sel: ScoredSelection, home_pts: float, away_pts: float) -> bool | None:
    code = sel.selection_code
    line = sel.line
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
    return None


def _build_team_input_from_history(
    team_name: str,
    side: str,
    league: str,
    game_dt: datetime,
    team_hist: dict[str, list[dict[str, float | None]]],
    last_dt_map: dict[str, datetime],
) -> TeamInput:
    aligned = build_backtest_aligned_team_metrics(
        team_name=team_name,
        league=league,
        game_dt=game_dt,
        history_by_team=team_hist,
        last_game_dt_by_team=last_dt_map,
    )
    prev_dt = last_dt_map.get(norm_team(team_name))
    rest_days = max(1, int((game_dt - prev_dt).total_seconds() // 86400)) if prev_dt else 2
    is_b2b = bool(prev_dt and ((game_dt - prev_dt).total_seconds() <= 28.0 * 3600.0))

    return TeamInput(
        name=team_name,
        side=side,
        pace=aligned["pace"],
        ortg=aligned["ortg"],
        drtg=aligned["drtg"],
        rest_days=rest_days,
        is_back_to_back=is_b2b,
        missing_impact=0.0,
        rest_conf=aligned["rest_conf"],
        form_delta=aligned["form_delta"],
        h1_ppg=aligned["h1_ppg"],
        h1_oppg=aligned["h1_oppg"],
    )


def run_backtest(
    leagues: tuple[str, ...] = ("NBA", "EUROLEAGUE"),
    days_back: int = 90,
    config_path: str = "config/settings.yml",
) -> dict[str, Any]:
    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    bankroll_cfg = cfg.get("bankroll", {})
    base_stake_pct = float(bankroll_cfg.get("base_stake_pct", 0.02)) * 100.0
    now_utc = datetime.now(timezone.utc)

    match_settled = 0
    match_won = 0
    sel_settled = 0
    sel_won = 0
    bankroll_delta_pct = 0.0

    for lg in leagues:
        prior_cfg = LEAGUE_PRIOR_CONFIG.get(lg)
        league_cfg = cfg.get("leagues", {}).get(lg, {})
        if not prior_cfg:
            continue

        min_score = int(league_cfg.get("min_score", 80))
        min_prob = float(league_cfg.get("min_prob", 0.78))
        max_signals = int(league_cfg.get("max_signals_per_match", 2))
        reg_minutes = 48 if lg == "NBA" else 40

        games = fetch_completed_history_games(lg, now_utc, days_back=days_back)
        team_hist: dict[str, list[dict[str, float | None]]] = defaultdict(list)
        last_dt_map: dict[str, datetime] = {}
        warmup_cutoff = now_utc - timedelta(days=days_back)

        for g in games:
            home_name = str(g["home_name"])
            away_name = str(g["away_name"])
            home_pts = float(g["home_pts"])
            away_pts = float(g["away_pts"])
            home_h1 = g.get("home_h1")
            away_h1 = g.get("away_h1")
            game_dt: datetime = g["start_dt"]

            if game_dt >= warmup_cutoff:
                home_in = _build_team_input_from_history(
                    home_name, "home", lg, game_dt, team_hist, last_dt_map
                )
                away_in = _build_team_input_from_history(
                    away_name, "away", lg, game_dt, team_hist, last_dt_map
                )
                proj = build_projection(home_in, away_in, reg_minutes)
                scored = evaluate_all_markets(proj, is_nba=(lg == "NBA"))
                picked = filter_selections(
                    scored,
                    min_score=min_score,
                    min_prob=min_prob,
                    max_signals_per_match=max_signals,
                )

                if picked:
                    verdicts: list[bool] = []
                    for item in picked:
                        w = _eval_single_selection(item, home_pts, away_pts)
                        if w is not None:
                            sel_settled += 1
                            if w:
                                sel_won += 1
                            verdicts.append(w)

                    if verdicts:
                        all_ok = all(verdicts)
                        match_settled += 1
                        if all_ok:
                            match_won += 1
                            bankroll_delta_pct += base_stake_pct
                        else:
                            bankroll_delta_pct -= base_stake_pct

            hm = build_backtest_aligned_team_metrics(home_name, lg, game_dt, team_hist, last_dt_map)
            am = build_backtest_aligned_team_metrics(away_name, lg, game_dt, team_hist, last_dt_map)
            est_game_pace = max(
                float(prior_cfg["min_pace"]),
                min(float(prior_cfg["max_pace"]), (hm["pace"] + am["pace"]) * 0.5),
            )
            est_poss = _estimate_game_possessions(
                home_pts=home_pts,
                away_pts=away_pts,
                est_game_pace=est_game_pace,
                prior_ppg=float(prior_cfg["prior_ppg"]),
                prior_pace=float(prior_cfg["prior_pace"]),
                min_pace=float(prior_cfg["min_pace"]),
                max_pace=float(prior_cfg["max_pace"]),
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

    summary = {
        "match_settled": match_settled,
        "match_won": match_won,
        "match_win_rate_pct": round((match_won / match_settled) * 100.0, 1) if match_settled else 0.0,
        "selection_settled": sel_settled,
        "selection_won": sel_won,
        "selection_win_rate_pct": round((sel_won / sel_settled) * 100.0, 1) if sel_settled else 0.0,
        "bankroll_delta_pct": round(bankroll_delta_pct, 2),
    }
    print(
        f"[BACKTEST] Mac: {match_won}/{match_settled} (%{summary['match_win_rate_pct']:.1f}) | "
        f"Secim: {sel_won}/{sel_settled} (%{summary['selection_win_rate_pct']:.1f}) | "
        f"Kasa: %{summary['bankroll_delta_pct']:+.2f}"
    )
    return summary


if __name__ == "__main__":
    run_backtest()
