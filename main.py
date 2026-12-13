from datetime import datetime, timezone
import os
from pathlib import Path
import yaml

from src.adapters.euroleague import fetch_euroleague_matches
from src.adapters.nba import fetch_nba_matches
from src.bot.telegram_sender import format_signal_message, send_signal_message
from src.engine.filters import filter_selections
from src.engine.markets import evaluate_all_markets
from src.engine.projection import MatchProjection, TeamInput, build_projection
from src.engine.settlement import settle_signals_and_update_stats
from src.storage.state_store import load_state, save_state


def _team_to_input(team) -> TeamInput:
    missing_impact = sum(p.impact_rating for p in team.missing_players)
    return TeamInput(
        name=team.name,
        side=team.side,
        pace=team.metrics.pace,
        ortg=team.metrics.ortg,
        drtg=team.metrics.drtg,
        efg_pct=team.metrics.efg_pct,
        tov_pct=team.metrics.tov_pct,
        orb_pct=team.metrics.orb_pct,
        ft_rate=team.metrics.ft_rate,
        first_half_net_rtg=team.metrics.first_half_net_rtg,
        rest_days=team.rest_days,
        is_back_to_back=team.is_back_to_back,
        travel_km=team.travel_km,
        missing_impact=missing_impact,
    )


def run() -> None:
    cfg = yaml.safe_load(Path("config/settings.yml").read_text(encoding="utf-8"))
    tz_name = cfg.get("timezone", "Europe/Istanbul")
    now_utc = datetime.now(timezone.utc)
    state = load_state("data/signals_state.json")

    bankroll_cfg = cfg.get("bankroll", {})
    total_cash = float(bankroll_cfg.get("total_cash", 30000.0))
    base_stake_pct = float(bankroll_cfg.get("base_stake_pct", 0.02))
    stake_try = round(total_cash * base_stake_pct, 2)

    stats = settle_signals_and_update_stats(
        state,
        now_utc,
        total_cash=total_cash,
        base_stake_pct=base_stake_pct,
    )
    bankroll_delta_pct = float(stats.get("bankroll_delta_pct", 0.0))
    print(
        f"[STATS] Sonuclanmis: {stats['settled']} | "
        f"Kazanc: {stats['won']} | Kayip: {stats['lost']} | "
        f"Basari: %{stats['win_rate_pct']:.1f} | "
        f"Kasa Etkisi: %{bankroll_delta_pct:+.2f}"
    )

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    matches = []
    matches.extend(fetch_euroleague_matches(now_utc, tz_name))
    matches.extend(fetch_nba_matches(now_utc, tz_name))
    print(f"[PIPELINE] Analiz edilecek mac sayisi: {len(matches)}")

    sent_count = 0
    for match in matches:
        league_cfg = cfg["leagues"][match.league]
        is_nba = match.league == "NBA"

        home_in = _team_to_input(match.home_team)
        away_in = _team_to_input(match.away_team)
        proj: MatchProjection = build_projection(home_in, away_in, match.regulation_minutes)

        scored = evaluate_all_markets(proj, is_nba)
        picked = filter_selections(
            scored,
            min_score=int(league_cfg["min_score"]),
            min_prob=float(league_cfg["min_prob"]),
            max_signals_per_match=int(league_cfg["max_signals_per_match"]),
        )
        if not picked:
            continue

        sig_key = f"{match.match_id}|{'_'.join(s.selection_code for s in picked)}"

        match_info = {
            "league": match.league,
            "target_window": match.target_window,
            "home_name": match.home_team.name,
            "away_name": match.away_team.name,
            "kickoff_local": match.kickoff_local,
            "expected_margin_home": proj.expected_margin_home,
            "expected_total_points": proj.expected_total_points,
            "expected_pace": proj.expected_pace,
        }
        sel_dicts = [s.__dict__ for s in picked]
        msg_text = format_signal_message(
            match_info,
            sel_dicts,
            stake_try,
            stats,
            stake_pct=base_stake_pct * 100.0,
        )

        if bot_token and chat_id:
            send_signal_message(bot_token, chat_id, msg_text)
            sent_count += 1

        existing = state["signals"].get(sig_key, {})
        existing_tracking = existing.get("tracking", {})
        preserved_result = existing_tracking.get("result")
        if preserved_result not in ("WON", "LOST"):
            preserved_result = "OPEN"

        tracking_data = {
            "result": preserved_result,
            "stake_try": stake_try,
            "stake_pct": round(base_stake_pct * 100.0, 2),
        }
        for extra_key in ("settled_at_utc", "final_score", "pnl_pct"):
            if extra_key in existing_tracking:
                tracking_data[extra_key] = existing_tracking[extra_key]

        state["signals"][sig_key] = {
            "match_id": match.match_id,
            "league": match.league,
            "home_name": match.home_team.name,
            "away_name": match.away_team.name,
            "start_time_utc": match.start_time_utc,
            "target_window": match.target_window,
            "created_at_utc": existing.get("created_at_utc") or now_utc.isoformat(),
            "last_sent_at_utc": now_utc.isoformat(),
            "selections": sel_dicts,
            "tracking": tracking_data,
        }

    print(f"[PIPELINE] Gonderilen sinyal karti sayisi: {sent_count}")
    state["last_run_utc"] = now_utc.isoformat()
    save_state(state, "data/signals_state.json")


if __name__ == "__main__":
    run()
