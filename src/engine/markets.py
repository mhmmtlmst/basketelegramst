from dataclasses import dataclass
import math
from src.engine.projection import MatchProjection


@dataclass
class MarketInput:
    selection_code: str
    odds: float
    line: float | None = None


@dataclass
class ScoredSelection:
    market_code: str
    selection_code: str
    line: float | None
    odds: float
    model_prob: float
    expected_value: float
    score: int


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _compute_prob(code: str, line: float | None, proj: MatchProjection, is_nba: bool) -> float:
    margin_std = 11.5 if is_nba else 9.8
    fh_std = 7.6 if is_nba else 6.5
    total_std = 14.5 if is_nba else 11.8

    if code == "MS1":
        return proj.home_win_prob
    if code == "MS2":
        return 1.0 - proj.home_win_prob
    if code == "IY1":
        return proj.home_first_half_win_prob
    if code == "IY2":
        return 1.0 - proj.home_first_half_win_prob

    if code == "HMS1" and line is not None:
        z = (proj.expected_margin_home + line) / margin_std
        return min(0.95, max(0.05, _normal_cdf(z)))
    if code == "HMS2" and line is not None:
        z = (proj.expected_margin_home + line) / margin_std
        return min(0.95, max(0.05, 1.0 - _normal_cdf(z)))

    if code == "HIY1" and line is not None:
        z = (proj.expected_first_half_margin_home + line) / fh_std
        return min(0.92, max(0.08, _normal_cdf(z)))
    if code == "HIY2" and line is not None:
        z = (proj.expected_first_half_margin_home + line) / fh_std
        return min(0.92, max(0.08, 1.0 - _normal_cdf(z)))

    if code == "UST" and line is not None:
        z = (proj.expected_total_points - line) / total_std
        return min(0.92, max(0.08, _normal_cdf(z)))
    if code == "ALT" and line is not None:
        z = (proj.expected_total_points - line) / total_std
        return min(0.92, max(0.08, 1.0 - _normal_cdf(z)))

    p_iy1 = proj.home_first_half_win_prob
    p_iy2 = 1.0 - p_iy1
    p_ms1 = proj.home_win_prob
    p_ms2 = 1.0 - p_ms1

    if code == "IY_MS_1_1":
        return round(min(0.85, max(0.03, p_iy1 * p_ms1 * 1.18)), 4)
    if code == "IY_MS_2_2":
        return round(min(0.85, max(0.03, p_iy2 * p_ms2 * 1.18)), 4)
    if code == "IY_MS_1_2":
        return round(min(0.45, max(0.01, p_iy1 * p_ms2 * 0.72)), 4)
    if code == "IY_MS_2_1":
        return round(min(0.45, max(0.01, p_iy2 * p_ms1 * 0.72)), 4)

    return 0.5


def score_selection(item: MarketInput, proj: MatchProjection, is_nba: bool) -> ScoredSelection:
    market_map = {
        "MS1": "MS", "MS2": "MS",
        "IY1": "IY", "IY2": "IY",
        "HMS1": "HMS", "HMS2": "HMS",
        "HIY1": "HIY", "HIY2": "HIY",
        "UST": "ALT_UST", "ALT": "ALT_UST",
        "IY_MS_1_1": "IY_MS", "IY_MS_2_2": "IY_MS",
        "IY_MS_1_2": "IY_MS", "IY_MS_2_1": "IY_MS",
    }
    prob = _compute_prob(item.selection_code, item.line, proj, is_nba)
    ev = (prob * item.odds) - 1.0

    prob_edge_component = max(0.0, min(55.0, (prob - 0.50) * 180.0))
    ev_component = max(0.0, min(45.0, ev * 320.0))
    total_score = int(round(min(100.0, prob_edge_component + ev_component)))

    return ScoredSelection(
        market_code=market_map.get(item.selection_code, "OTHER"),
        selection_code=item.selection_code,
        line=item.line,
        odds=item.odds,
        model_prob=round(prob, 4),
        expected_value=round(ev, 4),
        score=total_score,
    )
