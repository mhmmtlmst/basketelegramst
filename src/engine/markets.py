from dataclasses import dataclass
import math
from src.engine.projection import MatchProjection


@dataclass
class ScoredSelection:
    market_code: str
    selection_code: str
    line: float | None
    model_prob: float
    score: int
    edge: float = 0.0


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _round_half(val: float) -> float:
    return round(val * 2.0) / 2.0


def qualifies_80_plus(sel: ScoredSelection) -> bool:
    code = sel.selection_code
    edge = float(sel.edge)
    prob = float(sel.model_prob)
    score = int(sel.score)

    if score < 80:
        return False
    if score >= 90 and prob >= 0.82:
        return True
    if code == "HMS2":
        return edge >= 6.5 and prob >= 0.79
    if code == "MS2":
        return edge >= 8.5 and prob >= 0.81
    if code == "MS1":
        return edge >= 13.0 and prob >= 0.86
    if code == "HIY2":
        return edge >= 6.0 and prob >= 0.83
    if code in {"IY1", "IY2", "HMS1", "HIY1"}:
        return edge >= 7.5 and prob >= 0.86
    if code in {"ALT", "UST"}:
        return edge >= 8.0 and prob >= 0.81
    return False


def evaluate_all_markets(proj: MatchProjection, is_nba: bool) -> list[ScoredSelection]:
    margin_std = 11.5 if is_nba else 9.8
    fh_std = 7.6 if is_nba else 6.5
    total_std = 14.5 if is_nba else 11.8

    p_ms1 = proj.home_win_prob
    p_ms2 = round(1.0 - p_ms1, 4)
    p_iy1 = proj.home_first_half_win_prob
    p_iy2 = round(1.0 - p_iy1, 4)

    # (market_code, selection_code, line, prob, point_edge)
    candidates: list[tuple[str, str, float | None, float, float]] = [
        ("MS", "MS1", None, p_ms1, max(0.0, proj.expected_margin_home)),
        ("MS", "MS2", None, p_ms2, max(0.0, -proj.expected_margin_home)),
        ("IY", "IY1", None, p_iy1, max(0.0, proj.expected_first_half_margin_home)),
        ("IY", "IY2", None, p_iy2, max(0.0, -proj.expected_first_half_margin_home)),
    ]

    if abs(proj.expected_margin_home) >= 3.0:
        if proj.expected_margin_home > 0:
            h_line = -_round_half(proj.expected_margin_home * 0.65)
            h_edge = abs(proj.expected_margin_home + h_line)
            p_hms1 = min(0.92, max(0.08, _normal_cdf(h_edge / margin_std)))
            candidates.append(("HMS", "HMS1", h_line, round(p_hms1, 4), h_edge))
        else:
            a_line = -_round_half(abs(proj.expected_margin_home) * 0.65)
            a_edge = abs(abs(proj.expected_margin_home) + a_line)
            p_hms2 = min(0.92, max(0.08, _normal_cdf(a_edge / margin_std)))
            candidates.append(("HMS", "HMS2", a_line, round(p_hms2, 4), a_edge))

    if abs(proj.expected_first_half_margin_home) >= 2.0:
        if proj.expected_first_half_margin_home > 0:
            fh_line = -_round_half(proj.expected_first_half_margin_home * 0.65)
            fh_edge = abs(proj.expected_first_half_margin_home + fh_line)
            p_hiy1 = min(0.90, max(0.10, _normal_cdf(fh_edge / fh_std)))
            candidates.append(("HIY", "HIY1", fh_line, round(p_hiy1, 4), fh_edge))
        else:
            fa_line = -_round_half(abs(proj.expected_first_half_margin_home) * 0.65)
            fa_edge = abs(abs(proj.expected_first_half_margin_home) + fa_line)
            p_hiy2 = min(0.90, max(0.10, _normal_cdf(fa_edge / fh_std)))
            candidates.append(("HIY", "HIY2", fa_line, round(p_hiy2, 4), fa_edge))

    p_11 = round(min(0.85, max(0.03, p_iy1 * p_ms1 * 1.18)), 4)
    p_22 = round(min(0.85, max(0.03, p_iy2 * p_ms2 * 1.18)), 4)
    candidates.append(("IY_MS", "IY_MS_1_1", None, p_11, abs(proj.expected_margin_home) * 0.7))
    candidates.append(("IY_MS", "IY_MS_2_2", None, p_22, abs(proj.expected_margin_home) * 0.7))

    ust_line = _round_half(proj.expected_total_points - 4.5)
    alt_line = _round_half(proj.expected_total_points + 4.5)
    ust_edge = max(0.0, proj.expected_total_points - ust_line)
    alt_edge = max(0.0, alt_line - proj.expected_total_points)
    p_ust = round(min(0.90, max(0.10, _normal_cdf(ust_edge / total_std))), 4)
    p_alt = round(min(0.90, max(0.10, 1.0 - _normal_cdf((proj.expected_total_points - alt_line) / total_std))), 4)
    candidates.append(("ALT_UST", "UST", ust_line, p_ust, ust_edge))
    candidates.append(("ALT_UST", "ALT", alt_line, p_alt, alt_edge))

    results: list[ScoredSelection] = []
    for m_code, s_code, line, prob, pt_edge in candidates:
        prob_edge = max(0.0, prob - 0.50)
        score = int(round(min(100.0, 50.0 + prob_edge * 145.0)))
        item = ScoredSelection(
            market_code=m_code,
            selection_code=s_code,
            line=line,
            model_prob=prob,
            score=score,
            edge=round(pt_edge, 2),
        )
        # 80+ bandinda kalibre edilmemis asiri yuksek puanlari 79'a cek
        if item.score >= 80 and not qualifies_80_plus(item):
            item.score = 79
        results.append(item)
    return results
