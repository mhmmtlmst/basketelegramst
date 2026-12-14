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
    return round(float(val) * 2.0) / 2.0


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
    if code == "HMS1":
        return edge >= 7.0 and prob >= 0.80
    if code == "MS2":
        return edge >= 8.5 and prob >= 0.81
    if code == "MS1":
        return edge >= 12.0 and prob >= 0.84
    if code in {"HIY1", "HIY2"}:
        return edge >= 5.5 and prob >= 0.80
    if code in {"IY1", "IY2"}:
        return edge >= 6.0 and prob >= 0.80
    if code in {"ALT", "UST"}:
        return edge >= 6.0 and prob >= 0.79
    return False


def evaluate_all_markets(
    proj: MatchProjection,
    is_nba: bool,
    external_handicap_line: float | None = None,
    external_total_line: float | None = None,
) -> list[ScoredSelection]:
    m_std = 11.5 if is_nba else 9.8
    t_std = 12.0 if is_nba else 10.5
    fh_std = m_std * 0.68
    prior_total = 224.0 if is_nba else 161.0

    margin = float(proj.expected_margin_home)
    total = float(proj.expected_total_points)
    exp_iy_margin = float(proj.expected_first_half_margin_home)
    rest_edge = float(proj.rest_edge)
    form_edge = float(proj.form_edge)

    candidates: list[ScoredSelection] = []

    # 1) Maç Sonu (MS1 / MS2)
    abs_m = abs(margin)
    side_sign = 1.0 if margin >= 0 else -1.0
    ms_code = "MS1" if margin >= 0 else "MS2"
    ms_prob = _normal_cdf(max(abs_m, 0.5) / m_std)
    ms_bonus = (rest_edge * side_sign * 1.0) + max(-2.5, min(2.5, form_edge * side_sign * 0.3))
    ms_score = min(100, max(50, int(round(ms_prob * 100 + ms_bonus))))
    candidates.append(
        ScoredSelection(
            market_code="MS",
            selection_code=ms_code,
            line=None,
            model_prob=round(ms_prob, 4),
            score=ms_score,
            edge=round(abs_m, 2),
        )
    )

    # 2) Handikap (HMS1 / HMS2)
    if external_handicap_line is not None:
        handicap_line = float(external_handicap_line)
        if margin >= 0:
            edge_h = abs(margin + handicap_line)
            code_h = "HMS1"
        else:
            edge_h = abs(-margin + handicap_line)
            code_h = "HMS2"
    else:
        if margin >= 0:
            handicap_line = -math.floor(abs_m * 2.0) / 2.0
            if handicap_line == 0.0:
                handicap_line = -2.5
            edge_h = max(abs(margin + handicap_line), abs_m * 0.5)
            code_h = "HMS1"
        else:
            handicap_line = math.floor(abs_m * 2.0) / 2.0
            if handicap_line == 0.0:
                handicap_line = -2.5
            edge_h = max(abs(-margin + handicap_line), abs_m * 0.5)
            code_h = "HMS2"

    prob_h = _normal_cdf(max(edge_h, 0.5) / m_std)
    score_h = min(100, max(50, int(round(prob_h * 100 + form_edge * side_sign * 0.25))))
    candidates.append(
        ScoredSelection(
            market_code="HMS",
            selection_code=code_h,
            line=handicap_line,
            model_prob=round(prob_h, 4),
            score=score_h,
            edge=round(edge_h, 2),
        )
    )

    # 3) İlk Yarı Sonucu (IY1 / IY2)
    abs_iy_m = abs(exp_iy_margin)
    iy_code = "IY1" if exp_iy_margin >= 0 else "IY2"
    iy_prob = _normal_cdf(max(abs_iy_m, 0.5) / fh_std)
    iy_score = min(100, max(50, int(round(iy_prob * 100))))
    candidates.append(
        ScoredSelection(
            market_code="IY",
            selection_code=iy_code,
            line=None,
            model_prob=round(iy_prob, 4),
            score=iy_score,
            edge=round(abs_iy_m, 2),
        )
    )

    # 4) İlk Yarı Handikap (HIY1 / HIY2)
    if exp_iy_margin >= 0:
        hiy_line = -math.floor(abs_iy_m * 2.0) / 2.0
        if hiy_line == 0.0:
            hiy_line = -1.5
        edge_hiy = max(abs(exp_iy_margin + hiy_line), abs_iy_m * 0.5)
        code_hiy = "HIY1"
    else:
        hiy_line = math.floor(abs_iy_m * 2.0) / 2.0
        if hiy_line == 0.0:
            hiy_line = -1.5
        edge_hiy = max(abs(-exp_iy_m + hiy_line), abs_iy_m * 0.5)
        code_hiy = "HIY2"

    prob_hiy = _normal_cdf(max(edge_hiy, 0.5) / fh_std)
    score_hiy = min(100, max(50, int(round(prob_hiy * 100))))
    candidates.append(
        ScoredSelection(
            market_code="HIY",
            selection_code=code_hiy,
            line=hiy_line,
            model_prob=round(prob_hiy, 4),
            score=score_hiy,
            edge=round(edge_hiy, 2),
        )
    )

    # 5) Alt / Üst (ALT / UST)
    if external_total_line is not None:
        line_tot = float(external_total_line)
        diff_tot = abs(total - line_tot)
        tot_code = "UST" if total >= line_tot else "ALT"
    else:
        # Harici bahis çizgisi yoksa lig ortalamasına/projeksiyona göre dengeli çizgi ve fark üret
        blended_line = (total * 0.7) + (prior_total * 0.3)
        line_tot = _round_half(blended_line)
        diff_tot = abs(total - line_tot)
        tot_code = "UST" if total >= line_tot else "ALT"

    tot_prob = _normal_cdf(max(diff_tot, 0.5) / t_std)
    tot_score = min(100, max(50, int(round(tot_prob * 100))))
    candidates.append(
        ScoredSelection(
            market_code="ALT_UST",
            selection_code=tot_code,
            line=line_tot,
            model_prob=round(tot_prob, 4),
            score=tot_score,
            edge=round(diff_tot, 2),
        )
    )

    return candidates
