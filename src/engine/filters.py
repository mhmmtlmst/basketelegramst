from src.engine.markets import ScoredSelection


def filter_selections(
    selections: list[ScoredSelection],
    min_score: int,
    min_ev: float,
    max_signals_per_match: int,
) -> list[ScoredSelection]:
    qualified = [
        s for s in selections
        if s.score >= min_score and s.expected_value >= min_ev
    ]
    qualified.sort(key=lambda s: (s.score, s.expected_value), reverse=True)

    picked: list[ScoredSelection] = []
    seen_groups: set[tuple[str, str]] = set()

    for sel in qualified:
        side_tag = "1" if sel.selection_code.endswith("1") or sel.selection_code.endswith("_1_1") else (
            "2" if sel.selection_code.endswith("2") or sel.selection_code.endswith("_2_2") else sel.selection_code
        )
        group_key = (sel.market_code, side_tag)
        if group_key in seen_groups:
            continue
        seen_groups.add(group_key)
        picked.append(sel)
        if len(picked) >= max_signals_per_match:
            break

    return picked
