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


def _clamp_missing_impact(raw_val: float) -> float:
    return max(-8.0, min(8.0, float(raw_val))) * 0.25


def _four_factors_rtg_adj(team: TeamInput) -> float:
    has_any = any(abs(float(x)) > 1e-9 for x in (team.efg_pct, team.tov_pct, team.orb_pct, team.ft_rate))
    if not has_any:
        return 0.0

    efg_norm = team.efg_pct / 100.0 if team.efg_pct > 1.5 else team.efg_pct
    tov_norm = team.tov_pct / 100.0 if team.tov_pct > 1.5 else team.tov_pct
    orb_norm = team.orb_pct / 100.0 if team.orb_pct > 1.5 else team.orb_pct
    ftr_norm = team.ft_rate / 100.0 if team.ft_rate > 1.5 else team.ft_rate

    adj = (
        ((efg_norm - 0.52) * 35.0)
        - ((tov_norm - 0.14) * 25.0)
        + ((orb_norm - 0.27) * 12.0)
        + ((ftr_norm - 0.24) * 8.0)
    )
    return max(-4.0, min(4.0, adj))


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

    home_missing_adj = _clamp_missing_impact(home.missing_impact)
    away_missing_adj = _clamp_missing_impact(away.missing_impact)

    home_eff_ortg = max(70.0, float(home.ortg) + _four_factors_rtg_adj(home))
    away_eff_ortg = max(70.0, float(away.ortg) + _four_factors_rtg_adj(away))

    exp_home = (home_eff_ortg * float(away.drtg) / max(base_rtg, 50.0)) * (expected_pace / 100.0) + hc + home_missing_adj
    exp_away = (away_eff_ortg * float(home.drtg) / max(base_rtg, 50.0)) * (expected_pace / 100.0) - hc + away_missing_adj
    expected_margin_home = exp_home - exp_away
    expected_total_points = exp_home + exp_away

    h1_home_ppg = home.h1_ppg if home.h1_ppg is not None else (exp_home * 0.49)
    h1_away_ppg = away.h1_ppg if away.h1_ppg is not None else (exp_away * 0.49)
    h1_home_oppg = home.h1_oppg if home.h1_oppg is not None else (exp_home * 0.49)
    h1_away_oppg = away.h1_oppg if away.h1_oppg is not None else (exp_away * 0.49)

    h1_home_est = ((h1_home_ppg + h1_away_oppg) * 0.5) + (hc * 0.40) + (home_missing_adj * 0.5)
    h1_away_est = ((h1_away_ppg + h1_home_oppg) * 0.5) - (hc * 0.40) + (away_missing_adj * 0.5)
    expected_first_half_margin_home = (h1_home_est - h1_away_est) * 0.65 + (expected_margin_home * 0.52) * 0.35
    expected_first_half_total = round(expected_total_points * 0.485, 1)

    if abs(expected_margin_home) < 1e-9:
        home_win_prob = 0.5
    else:
        raw_win = _normal_cdf(expected_margin_home / margin_std)
        home_win_prob = round(min(0.99, max(0.01, raw_win)), 4)

    if abs(expected_first_half_margin_home) < 1e-9:
        home_first_half_win_prob = 0.5
    else:
        raw_fh_win = _normal_cdf(expected_first_half_margin_home / fh_std)
        home_first_half_win_prob = round(min(0.99, max(0.01, raw_fh_win)), 4)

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
