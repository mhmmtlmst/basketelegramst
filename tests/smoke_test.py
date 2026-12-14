from datetime import datetime, timedelta, timezone

from src.engine.filters import filter_selections
from src.engine.markets import ScoredSelection, evaluate_all_markets
from src.engine.projection import MatchProjection, TeamInput, build_projection
from src.engine.settlement import settle_signals_and_update_stats


def test_filter_80_plus_and_fallback() -> None:
    s1 = ScoredSelection("HMS", "HMS2", -4.5, 0.84, 86, edge=7.2)
    s2 = ScoredSelection("ALT_UST", "UST", 162.5, 0.85, 88, edge=8.5)
    s3 = ScoredSelection("MS", "MS1", None, 0.76, 77, edge=4.0)

    picked_multi = filter_selections([s1, s2, s3], min_score=80, min_prob=0.78, max_signals_per_match=2)
    assert [x.selection_code for x in picked_multi] == ["UST", "HMS2"]

    low_1 = ScoredSelection("MS", "MS1", None, 0.79, 78, edge=5.0)
    low_2 = ScoredSelection("HMS", "HMS2", -3.5, 0.81, 79, edge=6.0)
    picked_single = filter_selections([low_1, low_2], min_score=80, min_prob=0.78, max_signals_per_match=2)
    assert len(picked_single) == 1
    assert picked_single[0].selection_code == "HMS2"
    assert picked_single[0].score <= 79


def test_projection_and_markets() -> None:
    home = TeamInput(name="Team A", side="home", pace=72.0, ortg=114.0, drtg=106.0, missing_impact=-2.0)
    away = TeamInput(name="Team B", side="away", pace=70.0, ortg=108.0, drtg=111.0, missing_impact=0.0)
    proj: MatchProjection = build_projection(home, away, regulation_minutes=40)
    scored = evaluate_all_markets(proj, is_nba=False)
    assert len(scored) >= 5
    assert 0.0 <= proj.home_win_prob <= 1.0

    away_fav_proj = MatchProjection(
        expected_pace=99.0,
        expected_total_points=225.0,
        expected_first_half_total=109.0,
        expected_margin_home=-8.0,
        expected_first_half_margin_home=-4.0,
        home_win_prob=0.24,
        home_first_half_win_prob=0.30,
    )
    away_scored = evaluate_all_markets(away_fav_proj, is_nba=True)
    hms2_sel = next((s for s in away_scored if s.selection_code == "HMS2"), None)
    assert hms2_sel is not None and hms2_sel.line is not None and hms2_sel.line < 0


def test_settlement_skips_missing_h1() -> None:
    now_utc = datetime.now(timezone.utc)
    past_start = (now_utc - timedelta(hours=5)).isoformat()
    state = {
        "signals": {
            "EL_ESPN_999|IY1": {
                "match_id": "EL_ESPN_999",
                "league": "EUROLEAGUE",
                "home_name": "NonExistentHome",
                "away_name": "NonExistentAway",
                "start_time_utc": past_start,
                "selections": [{"selection_code": "IY1", "line": None, "score": 82, "model_prob": 0.86}],
                "tracking": {"result": "OPEN"},
            }
        }
    }
    stats = settle_signals_and_update_stats(state, now_utc)
    assert stats["settled"] == 0
    assert state["signals"]["EL_ESPN_999|IY1"]["tracking"]["result"] == "OPEN"


if __name__ == "__main__":
    test_filter_80_plus_and_fallback()
    test_projection_and_markets()
    test_settlement_skips_missing_h1()
    print("[SMOKE_TEST] Tum temel kontroller basarili.")
