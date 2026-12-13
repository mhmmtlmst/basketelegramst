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


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _round_half(val: float) -> float:
    return round(val * 2.0) / 2.0


def evaluate_all_markets(proj: MatchProjection, is_nba: bool) -> list[ScoredSelection]:
    """Oran gerektirmeden tum pazarlari (MS, IY, HMS, HIY, IY/MS, ALT/UST) projeksiyondan uretip puanlar."""
    margin_std = 11.5 if is_nba else 9.8
    fh_std = 7.6 if is_nba else 6.5
    total_std = 14.5 if is_nba else 11.8

    p_ms1 = proj.home_win_prob
    p_ms2 = round(1.0 - p_ms1, 4)
    p_iy1 = proj.home_first_half_win_prob
    p_iy2 = round(1.0 - p_iy1, 4)

    candidates: list[tuple[str, str, float | None, float]] = [
        ("MS", "MS1", None, p_ms1),
        ("MS", "MS2", None, p_ms2),
        ("IY", "IY1", None, p_iy1),
        ("IY", "IY2", None, p_iy2),
    ]

    # Projeksiyon farkina gore muhafazakar handikap hattı (model margin'in %65'i)
    if abs(proj.expected_margin_home) >= 3.0:
        if proj.expected_margin_home > 0:
            h_line = -_round_half(proj.expected_margin_home * 0.65)
            p_hms1 = min(0.92, max(0.08, _normal_cdf((proj.expected_margin_home + h_line) / margin_std)))
            candidates.append(("HMS", "HMS1", h_line, round(p_hms1, 4)))
        else:
            a_line = -_round_half(abs(proj.expected_margin_home) * 0.65)
            p_hms2 = min(0.92, max(0.08, _normal_cdf((abs(proj.expected_margin_home) + a_line) / margin_std)))
            candidates.append(("HMS", "HMS2", a_line, round(p_hms2, 4)))

    # Ilk yari handikap
    if abs(proj.expected_first_half_margin_home) >= 2.0:
        if proj.expected_first_half_margin_home > 0:
            fh_line = -_round_half(proj.expected_first_half_margin_home * 0.65)
            p_hiy1 = min(0.90, max(0.10, _normal_cdf((proj.expected_first_half_margin_home + fh_line) / fh_std)))
            candidates.append(("HIY", "HIY1", fh_line, round(p_hiy1, 4)))
        else:
            fa_line = -_round_half(abs(proj.expected_first_half_margin_home) * 0.65)
            p_hiy2 = min(0.90, max(0.10, _normal_cdf((abs(proj.expected_first_half_margin_home) + fa_line) / fh_std)))
            candidates.append(("HIY", "HIY2", fa_line, round(p_hiy2, 4)))

    # IY/MS kombinasyonlari
    p_11 = round(min(0.85, max(0.03, p_iy1 * p_ms1 * 1.18)), 4)
    p_22 = round(min(0.85, max(0.03, p_iy2 * p_ms2 * 1.18)), 4)
    candidates.append(("IY_MS", "IY_MS_1_1", None, p_11))
    candidates.append(("IY_MS", "IY_MS_2_2", None, p_22))

    # ALT / UST (projeksiyon toplam sayisinin 4.5 puan alt/ust baremi)
    ust_line = _round_half(proj.expected_total_points - 4.5)
    alt_line = _round_half(proj.expected_total_points + 4.5)
    p_ust = round(min(0.90, max(0.10, _normal_cdf((proj.expected_total_points - ust_line) / total_std))), 4)
    p_alt = round(min(0.90, max(0.10, 1.0 - _normal_cdf((proj.expected_total_points - alt_line) / total_std))), 4)
    candidates.append(("ALT_UST", "UST", ust_line, p_ust))
    candidates.append(("ALT_UST", "ALT", alt_line, p_alt))

    results: list[ScoredSelection] = []
    for m_code, s_code, line, prob in candidates:
        # %50 uzeri olasilik avantajini 0-100 guven puanina cevirir
        edge = max(0.0, prob - 0.50)
        score = int(round(min(100.0, 50.0 + edge * 145.0)))
        results.append(
            ScoredSelection(
                market_code=m_code,
                selection_code=s_code,
                line=line,
                model_prob=prob,
                score=score,
            )
        )
    return results
