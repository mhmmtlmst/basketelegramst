from src.engine.markets import ScoredSelection, qualifies_80_plus


def filter_selections(
    selections: list[ScoredSelection],
    min_score: int,
    min_prob: float,
    max_signals_per_match: int,
) -> list[ScoredSelection]:
    _ = (min_score, min_prob, max_signals_per_match)
    if not selections:
        return []

    qualified_80 = [c for c in selections if qualifies_80_plus(c)]
    qualified_80.sort(
        key=lambda x: (int(x.score), float(x.model_prob), float(x.edge)),
        reverse=True,
    )

    if qualified_80:
        chosen: list[ScoredSelection] = []
        seen_keys: set[str] = set()
        for item in qualified_80:
            key = f"{item.selection_code}|{item.line}"
            if key not in seen_keys:
                seen_keys.add(key)
                chosen.append(item)
        return chosen

    non_80_sorted = sorted(
        [c for c in selections if not qualifies_80_plus(c)],
        key=lambda x: (
            1 if x.selection_code in {"HMS2", "HIY2", "MS1"} else 0,
            float(x.model_prob),
            float(x.edge),
        ),
        reverse=True,
    )
    if not non_80_sorted:
        return []

    best_fallback = ScoredSelection(
        market_code=non_80_sorted[0].market_code,
        selection_code=non_80_sorted[0].selection_code,
        line=non_80_sorted[0].line,
        model_prob=non_80_sorted[0].model_prob,
        score=min(79, int(non_80_sorted[0].score)),
        edge=non_80_sorted[0].edge,
    )
    return [best_fallback]
