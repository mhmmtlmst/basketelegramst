from dataclasses import dataclass
import math


@dataclass
class TeamInput:
    name: str
    side: str  # "1" veya "2"
    pace: float
    ortg: float
    drtg: float
    efg_pct: float
    tov_pct: float
    orb_pct: float
    ft_rate: float
    first_half_net_rtg: float
    rest_days: int = 2
    is_back_to_back: bool = False
    travel_km: float = 0.0
    missing_impact: float = 0.0


@dataclass
class MatchProjection:
    expected_pace: float
    expected_total_points: float
    expected_first_half_total: float
    expected_margin_home: float
    expected_first_half_margin_home: float
    home_win_prob: float
    home_first_half_win_prob: float


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def build_projection(
    home: TeamInput,
    away: TeamInput,
    regulation_minutes: int,
) -> MatchProjection:
    base_pace = (home.pace + away.pace) / 2.0
    b2b_pace_adj = -0.8 if (home.is_back_to_back or away.is_back_to_back) else 0.0
    expected_pace = max(55.0, base_pace + b2b_pace_adj)

    home_fatigue = (
        (-1.6 if home.is_back_to_back else 0.0)
        + min(0.8, max(-0.5, (home.rest_days - 1) * 0.25))
        - min(1.0, home.travel_km / 4000.0)
    )
    away_fatigue = (
        (-1.6 if away.is_back_to_back else 0.0)
        + min(0.8, max(-0.5, (away.rest_days - 1) * 0.25))
        - min(1.0, away.travel_km / 4000.0)
    )

    home_net = (home.ortg - home.drtg) + home.missing_impact + home_fatigue + 1.8
    away_net = (away.ortg - away.drtg) + away.missing_impact + away_fatigue

    scale_factor = regulation_minutes / 48.0 if regulation_minutes == 48 else 0.85
    expected_margin_home = ((home_net - away_net) / 100.0) * expected_pace * scale_factor

    efficiency_factor = ((home.ortg + away.drtg + away.ortg + home.drtg) / 4.0) / 112.0
    expected_total_points = expected_pace * efficiency_factor * (2.0 if regulation_minutes == 48 else 2.15)

    fh_margin_diff = ((home.first_half_net_rtg - away.first_half_net_rtg) / 100.0) * (expected_pace * 0.48)
    expected_first_half_margin_home = 0.5 * expected_margin_home + 0.5 * fh_margin_diff
    expected_first_half_total = expected_total_points * 0.485

    margin_std = 11.5 if regulation_minutes == 48 else 9.8
    fh_std = 7.6 if regulation_minutes == 48 else 6.5

    home_win_prob = min(0.95, max(0.05, _normal_cdf(expected_margin_home / margin_std)))
    home_first_half_win_prob = min(0.92, max(0.08, _normal_cdf(expected_first_half_margin_home / fh_std)))

    return MatchProjection(
        expected_pace=round(expected_pace, 2),
        expected_total_points=round(expected_total_points, 1),
        expected_first_half_total=round(expected_first_half_total, 1),
        expected_margin_home=round(expected_margin_home, 1),
        expected_first_half_margin_home=round(expected_first_half_margin_home, 1),
        home_win_prob=round(home_win_prob, 4),
        home_first_half_win_prob=round(home_first_half_win_prob, 4),
    )
