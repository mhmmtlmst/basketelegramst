from collections import defaultdict
from datetime import datetime, timedelta, timezone
import importlib
import os
import sys
from typing import Any

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from src.engine.markets import ScoredSelection, evaluate_all_markets
from src.engine.projection import MatchProjection


def _find_callable(module_names: list[str], attr_names: list[str]) -> Any:
    for mod_name in module_names:
        try:
            mod = importlib.import_module(mod_name)
        except ModuleNotFoundError:
            continue
        for attr in attr_names:
            fn = getattr(mod, attr, None)
            if callable(fn):
                return fn
    return None


def _parse_iso_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _match_has_scores(match: dict[str, Any]) -> bool:
    return (
        match.get("home_score") is not None
        and match.get("away_score") is not None
    )


def _format_record(stats: dict[str, int]) -> str:
    wins = stats["W"]
    losses = stats["L"]
    total = wins + losses
    rate = (wins / total * 100.0) if total > 0 else 0.0
    return f"{total:3d} sinyal | {wins:3d}W / {losses:2d}L | Basari: %{rate:5.1f}"


def _fallback_settle(match: dict[str, Any], sel: ScoredSelection) -> str | None:
    try:
        home_score = float(match["home_score"])
        away_score = float(match["away_score"])
    except (KeyError, TypeError, ValueError):
        return None

    code = sel.selection_code
    line = sel.line

    if code == "MS1":
        return "W" if home_score > away_score else "L"
    if code == "MS2":
        return "W" if away_score > home_score else "L"
    if code == "HMS1" and line is not None:
        diff = (home_score + float(line)) - away_score
        if diff == 0:
            return None
        return "W" if diff > 0 else "L"
    if code == "HMS2" and line is not None:
        diff = (away_score + float(line)) - home_score
        if diff == 0:
            return None
        return "W" if diff > 0 else "L"
    if code == "UST" and line is not None:
        tot = home_score + away_score
        if tot == float(line):
            return None
        return "W" if tot > float(line) else "L"
    if code == "ALT" and line is not None:
        tot = home_score + away_score
        if tot == float(line):
            return None
        return "W" if tot < float(line) else "L"
    return None


def run_backtest(days_back: int = 90) -> dict[str, Any]:
    get_matches_fn = _find_callable(
        ["src.db", "db", "src.storage", "storage"],
        ["get_all_matches", "get_matches", "fetch_matches", "load_matches"],
    )
    proj_fn = _find_callable(
        ["src.engine.projection", "projection"],
        ["build_match_projection", "project_match", "create_projection"],
    )
    filter_fn = _find_callable(
        ["src.engine.filters", "filters"],
        ["filter_selections", "select_signals"],
    )
    settle_fn = _find_callable(
        ["src.engine.settlement", "settlement"],
        ["settle_selection", "evaluate_selection"],
    )

    if get_matches_fn is None or proj_fn is None:
        raise RuntimeError("Maç okuma veya projeksiyon fonksiyonu bulunamadı.")

    raw_matches = get_matches_fn()
    all_matches = list(raw_matches) if raw_matches is not None else []

    now_utc = datetime.now(timezone.utc)
    cutoff_dt = now_utc - timedelta(days=max(1, int(days_back)))

    finished_matches: list[dict[str, Any]] = []
    for m in all_matches:
        if not isinstance(m, dict) or not _match_has_scores(m):
            continue
        commence = _parse_iso_dt(m.get("commence_time"))
        if commence is not None and commence >= cutoff_dt:
            finished_matches.append(m)

    finished_matches.sort(key=lambda x: str(x.get("commence_time") or ""))

    nba_count = sum(1 for m in finished_matches if str(m.get("league", "")).upper() == "NBA")
    el_count = sum(1 for m in finished_matches if str(m.get("league", "")).upper() != "NBA")

    overall_stats = {"W": 0, "L": 0}
    league_stats: dict[str, dict[str, int]] = {
        "NBA": {"W": 0, "L": 0},
        "EUROLEAGUE": {"W": 0, "L": 0},
    }
    market_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"W": 0, "L": 0})
    band_stats: dict[str, dict[str, int]] = {
        "90+": {"W": 0, "L": 0},
        "80+": {"W": 0, "L": 0},
        "70+": {"W": 0, "L": 0},
    }

    min_score = int(os.getenv("MIN_SCORE", "70"))
    min_prob = float(os.getenv("MIN_PROB", "0.55"))
    max_signals_per_match = int(os.getenv("MAX_SIGNALS_PER_MATCH", "2"))

    signaled_matches = 0

    for match in finished_matches:
        league = str(match.get("league", "")).upper()
        is_nba = league == "NBA"
        league_key = "NBA" if is_nba else "EUROLEAGUE"

        try:
            proj = proj_fn(match, is_nba=is_nba)
        except TypeError:
            proj = proj_fn(match)

        if isinstance(proj, MatchProjection):
            if getattr(proj, "expected_first_half_margin_home", 0.0) == 0.0 and float(proj.expected_margin_home) != 0.0:
                proj.expected_first_half_margin_home = round(float(proj.expected_margin_home) * 0.5, 2)

        raw_selections = evaluate_all_markets(
            proj=proj,
            is_nba=is_nba,
            external_handicap_line=match.get("handicap_line"),
            external_total_line=match.get("total_line"),
        )

        if callable(filter_fn):
            selected = filter_fn(
                selections=raw_selections,
                min_score=min_score,
                min_prob=min_prob,
                max_signals_per_match=max_signals_per_match,
            )
        else:
            selected = [s for s in raw_selections if int(s.score) >= min_score and float(s.model_prob) >= min_prob][:max_signals_per_match]

        if not selected:
            continue

        signaled_matches += 1

        for sel in selected:
            outcome = settle_fn(match, sel) if callable(settle_fn) else _fallback_settle(match, sel)
            if outcome not in {"W", "L"}:
                continue

            overall_stats[outcome] += 1
            league_stats[league_key][outcome] += 1
            market_stats[sel.selection_code][outcome] += 1

            score = int(sel.score)
            if score >= 90:
                band_stats["90+"][outcome] += 1
            if score >= 80:
                band_stats["80+"][outcome] += 1
            if score >= 70:
                band_stats["70+"][outcome] += 1

    total_signals = overall_stats["W"] + overall_stats["L"]
    overall_rate = (overall_stats["W"] / total_signals * 100.0) if total_signals > 0 else 0.0

    nba_total = league_stats["NBA"]["W"] + league_stats["NBA"]["L"]
    nba_rate = (league_stats["NBA"]["W"] / nba_total * 100.0) if nba_total > 0 else 0.0

    el_total = league_stats["EUROLEAGUE"]["W"] + league_stats["EUROLEAGUE"]["L"]
    el_rate = (league_stats["EUROLEAGUE"]["W"] / el_total * 100.0) if el_total > 0 else 0.0

    print(f"[BACKTEST] Son {days_back} gunde tamamlanmis {nba_count} NBA + {el_count} EUROLEAGUE maci bulundu")
    print(f"(Sinyalli mac: {signaled_matches}/{len(finished_matches)}).")
    print()
    print("==========================================")
    print("--- GENEL (NBA + EUROLEAGUE) ---")
    print(f"Toplam Sinyal       : {total_signals}")
    print(f"Kazanan / Kayip     : {overall_stats['W']}W / {overall_stats['L']}L")
    print(f"Basari Orani        : %{overall_rate:.1f}")
    print("--- NBA ---")
    print(f"Toplam Sinyal       : {nba_total}")
    print(f"Kazanan / Kayip     : {league_stats['NBA']['W']}W / {league_stats['NBA']['L']}L")
    print(f"Basari Orani        : %{nba_rate:.1f}")
    print("--- EUROLEAGUE ---")
    print(f"Toplam Sinyal       : {el_total}")
    print(f"Kazanan / Kayip     : {league_stats['EUROLEAGUE']['W']}W / {league_stats['EUROLEAGUE']['L']}L")
    print(f"Basari Orani        : %{el_rate:.1f}")
    print("--- Pazar Bazli Performans ---")
    for code in sorted(market_stats.keys()):
        print(f"{code:6s}: {_format_record(market_stats[code])}")
    print("--- Guven Derecesine Gore Kirilim ---")
    for band in ["90+", "80+", "70+"]:
        print(f"{band:4s} Guven : {_format_record(band_stats[band])}")
    print("==========================================")

    return {
        "total_signals": total_signals,
        "wins": overall_stats["W"],
        "losses": overall_stats["L"],
        "win_rate": round(overall_rate, 2),
        "markets": dict(market_stats),
        "bands": band_stats,
    }
