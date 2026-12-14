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


def _eval_single_selection(
    sel: ScoredSelection,
    home_pts: float,
    away_pts: float,
    home_h1: float | None = None,
    away_h1: float | None = None,
) -> bool | None:
    code = sel.selection_code
    line = sel.line
    margin = float(home_pts) - float(away_pts)
    total = float(home_pts) + float(away_pts)

    if code == "MS1":
        return margin > 0
    if code == "MS2":
        return margin < 0
    if code == "HMS1" and line is not None:
        diff = margin + float(line)
        return None if diff == 0 else diff > 0
    if code == "HMS2" and line is not None:
        diff = -margin + float(line)
        return None if diff == 0 else diff > 0
    if code == "UST" and line is not None:
        diff = total - float(line)
        return None if diff == 0 else diff > 0
    if code == "ALT" and line is not None:
        diff = float(line) - total
        return None if diff == 0 else diff > 0

    if home_h1 is not None and away_h1 is not None:
        h1_margin = float(home_h1) - float(away_h1)
        if code == "IY1":
            return h1_margin > 0
        if code == "IY2":
            return h1_margin < 0
        if code == "HIY1" and line is not None:
            diff = h1_margin + float(line)
            return None if diff == 0 else diff > 0
        if code == "HIY2" and line is not None:
            diff = -h1_margin + float(line)
            return None if diff == 0 else diff > 0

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


def _summarize_records(records: list[tuple[int, bool]]) -> tuple[int, int, float]:
    won = sum(1 for _, w in records if w)
    lost = sum(1 for _, w in records if not w)
    total_cnt = won + lost
    rate = round((won / total_cnt) * 100.0, 1) if total_cnt > 0 else 0.0
    return won, lost, rate


def _print_scope_block(title: str, records: list[tuple[int, bool]]) -> None:
    won, lost, rate = _summarize_records(records)
    print(f"--- {title} ---")
    print(f"Toplam Sinyal        : {len(records)}")
    print(f"Kazanan / Kayip      : {won}W / {lost}L")
    print(f"Basari Orani         : %{rate:.1f}")


def run_backtest(
    leagues: tuple[str, ...] = ("NBA", "EUROLEAGUE"),
    days_back: int = 90,
    config_path: str = "config/settings.yml",
) -> dict[str, Any]:
    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    now_utc = datetime.now(timezone.utc)

    all_records: list[tuple[int, bool]] = []
    by_league_records: dict[str, list[tuple[int, bool]]] = {lg: [] for lg in leagues}
    by_market_records: dict[str, list[tuple[int, bool]]] = defaultdict(list)

    league_game_counts: dict[str, int] = {}
    signaled_matches = 0
    total_evaluated_matches = 0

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
        eval_count_lg = 0

        for g in games:
            home_name = str(g["home_name"])
            away_name = str(g["away_name"])
            home_pts = float(g["home_pts"])
            away_pts = float(g["away_pts"])
            home_h1 = g.get("home_h1")
            away_h1 = g.get("away_h1")
            game_dt: datetime = g["start_dt"]

            if game_dt >= warmup_cutoff:
                eval_count_lg += 1
                total_evaluated_matches += 1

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
                    match_had_valid = False
                    for item in picked:
                        w = _eval_single_selection(
                            item,
                            home_pts,
                            away_pts,
                            float(home_h1) if home_h1 is not None else None,
                            float(away_h1) if away_h1 is not None else None,
                        )
                        if w is not None:
                            match_had_valid = True
                            rec = (int(item.score), bool(w))
                            all_records.append(rec)
                            by_league_records[lg].append(rec)
                            by_market_records[str(item.selection_code)].append(rec)
                    if match_had_valid:
                        signaled_matches += 1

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

        league_game_counts[lg] = eval_count_lg

    nba_cnt = league_game_counts.get("NBA", 0)
    el_cnt = league_game_counts.get("EUROLEAGUE", 0)
    print(f"[BACKTEST] Son {days_back} gunde tamamlanmis {nba_cnt} NBA + {el_cnt} EUROLEAGUE maci bulundu")
    print(f"(Sinyalli mac: {signaled_matches}/{total_evaluated_matches}).")
    print("========================================")

    _print_scope_block("GENEL (NBA + EUROLEAGUE)", all_records)
    if "NBA" in by_league_records:
        _print_scope_block("NBA", by_league_records["NBA"])
    if "EUROLEAGUE" in by_league_records:
        _print_scope_block("EUROLEAGUE", by_league_records["EUROLEAGUE"])

    print("--- Pazar Bazli Performans ---")
    for code in sorted(by_market_records.keys()):
        m_recs = by_market_records[code]
        m_won, m_lost, m_rate = _summarize_records(m_recs)
        print(
            f"  {code:<6}: {len(m_recs):>3} sinyal | {m_won:>3}W / {m_lost:>3}L | "
            f"Basari: %{m_rate:>5.1f}"
        )

    print("--- Guven Derecesine Gore Kirilim ---")
    for min_th, label in ((90, "90+ Guven"), (80, "80+ Guven"), (70, "70+ Guven")):
        tier_recs = [r for r in all_records if r[0] >= min_th]
        t_won, t_lost, t_rate = _summarize_records(tier_recs)
        print(
            f"  {label:<11}: {len(tier_recs):>3} sinyal | {t_won:>3}W / {t_lost:>3}L | "
            f"Basari: %{t_rate:>5.1f}"
        )
    print("========================================")

    won_all, lost_all, rate_all = _summarize_records(all_records)

    return {
        "total_signals": len(all_records),
        "won": won_all,
        "lost": lost_all,
        "win_rate_pct": rate_all,
    }


if __name__ == "__main__":
    run_backtest()
