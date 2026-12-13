from dataclasses import dataclass
import math


@dataclass
class TeamInput:
    name: str
    side: str
    pace: float
    ortg: float
    drtg: float
    efg_pct: float = 0.0
    tov_pct: float = 0.0
    orb_pct: float = 0.0
    ft_rate: float = 0.0
    first_half_net_rtg: float = 0.0
    rest_days: int = 2
    is_back_to_back: bool = False
    travel_km: float = 0.0
    missing_impact: float = 0.0
    rest_conf: float = 0.0
    form_delta: float = 0.0
    h1_ppg: float | None = None
    h1_oppg: float | None = None


@dataclass
class MatchProjection:
    expected_pace: float
    expected_total_points: float
    expected_first_half_total: float
    expected_margin_home: float
    expected_first_half_margin_home: float
    home_win_prob: float
    home_first_half_win_prob: float
    rest_edge: float = 0.0
    form_edge: float = 0.0


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def build_projection(
    home: TeamInput,
    away: TeamInput,
    regulation_minutes: int,
) -> MatchProjection:
    is_nba = regulation_minutes == 48
    prior_ppg = 112.0 if is_nba else 80.5
    prior_pace = 98.5 if is_nba else 71.5
    min_pace = 80.0 if is_nba else 60.0
    max_pace = 115.0 if is_nba else 86.0
    base_hc = 1.1 if is_nba else 1.6
    margin_std = 11.5 if is_nba else 9.8
    fh_std = margin_std * 0.68

    expected_pace = max(min_pace, min(max_pace, (home.pace + away.pace) * 0.5))
    base_rtg = (prior_ppg / max(prior_pace, 50.0)) * 100.0
    rest_edge = float(home.rest_conf) - float(away.rest_conf)
    form_edge = float(home.form_delta) - float(away.form_delta)
    hc = max(0.0, base_hc + (rest_edge * 0.15))

    exp_home = (home.ortg * away.drtg / max(base_rtg, 50.0)) * (expected_pace / 100.0) + hc
    exp_away = (away.ortg * home.drtg / max(base_rtg, 50.0)) * (expected_pace / 100.0) - hc
    expected_margin_home = exp_home - exp_away
    expected_total_points = exp_home + exp_away

    h1_home_ppg = home.h1_ppg if home.h1_ppg is not None else (exp_home * 0.49)
    h1_away_ppg = away.h1_ppg if away.h1_ppg is not None else (exp_away * 0.49)
    h1_home_oppg = home.h1_oppg if home.h1_oppg is not None else (exp_home * 0.49)
    h1_away_oppg = away.h1_oppg if away.h1_oppg is not None else (exp_away * 0.49)

    h1_home_est = ((h1_home_ppg + h1_away_oppg) * 0.5) + (hc * 0.40)
    h1_away_est = ((h1_away_ppg + h1_home_oppg) * 0.5) - (hc * 0.40)
    expected_first_half_margin_home = (h1_home_est - h1_away_est) * 0.65 + (expected_margin_home * 0.52) * 0.35
    expected_first_half_total = round(expected_total_points * 0.485, 1)

    home_win_prob = min(0.99, max(0.01, _normal_cdf(max(abs(expected_margin_home), 0.5) / margin_std)))
    if expected_margin_home < 0:
        home_win_prob = round(1.0 - home_win_prob, 4)
    else:
        home_win_prob = round(home_win_prob, 4)

    home_fh_prob_raw = _normal_cdf(max(abs(expected_first_half_margin_home), 0.5) / fh_std)
    if expected_first_half_margin_home < 0:
        home_first_half_win_prob = round(1.0 - home_fh_prob_raw, 4)
    else:
        home_first_half_win_prob = round(home_fh_prob_raw, 4)

    return MatchProjection(
        expected_pace=round(expected_pace, 2),
        expected_total_points=round(expected_total_points, 1),
        expected_first_half_total=expected_first_half_total,
        expected_margin_home=round(expected_margin_home, 1),
        expected_first_half_margin_home=round(expected_first_half_margin_home, 1),
        home_win_prob=home_win_prob,
        home_first_half_win_prob=home_first_half_win_prob,
        rest_edge=round(rest_edge, 2),
        form_edge=round(form_edge, 2),
    )
