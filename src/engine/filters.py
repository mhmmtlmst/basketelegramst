from src.engine.markets import ScoredSelection, qualifies_80_plus


def filter_selections(
    selections: list[ScoredSelection],
    min_score: int,
    min_prob: float,
    max_signals_per_match: int,
) -> list[ScoredSelection]:
    if not selections:
        return []

    max_allowed = max(1, int(max_signals_per_match or 1))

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
                if len(chosen) >= max_allowed:
                    break
        return chosen

    non_80_candidates = [
        c
        for c in selections
        if not qualifies_80_plus(c) and float(c.model_prob) >= float(min_prob)
    ]
    if not non_80_candidates:
        return []

    non_80_sorted = sorted(
        non_80_candidates,
        key=lambda x: (
            1 if x.selection_code in {"HMS2", "HMS1", "IY1", "IY2", "HIY2", "HIY1", "MS1", "MS2", "ALT", "UST"} else 0,
            float(x.model_prob),
            float(x.edge),
        ),
        reverse=True,
    )

    capped_score = min(79, int(non_80_sorted[0].score))
    if int(min_score) > 0 and capped_score < min(79, int(min_score)):
        return []

    best_fallback = ScoredSelection(
        market_code=non_80_sorted[0].market_code,
        selection_code=non_80_sorted[0].selection_code,
        line=non_80_sorted[0].line,
        model_prob=non_80_sorted[0].model_prob,
        score=capped_score,
        edge=non_80_sorted[0].edge,
    )
    return [best_fallback]
