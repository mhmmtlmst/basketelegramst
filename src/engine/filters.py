from src.engine.markets import ScoredSelection, qualifies_80_plus


def filter_selections(
    selections: list[ScoredSelection],
    min_score: int,
    min_prob: float,
    max_signals_per_match: int,
) -> list[ScoredSelection]:
    qualified = [
        s for s in selections
        if s.score >= min_score
        and s.model_prob >= min_prob
        and (s.score < 80 or qualifies_80_plus(s))
    ]
    qualified.sort(key=lambda s: (s.score, s.model_prob, s.edge), reverse=True)

    picked: list[ScoredSelection] = []
    seen_markets: set[str] = set()

    for sel in qualified:
        if sel.market_code in seen_markets:
            continue
        seen_markets.add(sel.market_code)
        picked.append(sel)
        if len(picked) >= max_signals_per_match:
            break

    return picked
