"""Deterministic explanations for the fragrance finder."""

from dataclasses import dataclass
from typing import Any

WEIGHTS = {
    "family": 30,
    "category": 20,
    "budget": 20,
    "season": 10,
    "occasion": 10,
    "intensity": 10,
}

LABELS = {
    "family": "семейство аромата",
    "category": "категория",
    "budget": "бюджет",
    "season": "сезон",
    "occasion": "повод",
    "intensity": "интенсивность",
}


@dataclass(frozen=True)
class Recommendation:
    product: Any
    variant: Any
    match_percent: int
    reasons: tuple[str, ...]


def _value(item: Any) -> str:
    """Read either a linked SQLAlchemy relationship or a plain string."""
    if item is None:
        return ""
    return str(getattr(item, "slug", item)).casefold()


def _matches(actual: Any, expected: Any) -> bool:
    if not expected:
        return False
    if isinstance(actual, int):
        choice = _value(expected)
        if choice in {"soft", "light", "1"}:
            return actual in {1, 2}
        if choice in {"medium", "moderate", "3"}:
            return actual == 3
        if choice in {"strong", "intense", "5"}:
            return actual in {4, 5}
        return str(actual) == choice
    if _value(actual) == "all":
        return True
    return _value(expected) in [part.strip() for part in _value(actual).split(",")]


def recommend(products: list[Any], answers: dict[str, Any], limit: int = 6) -> list[Recommendation]:
    """Rank only in-stock, affordable variants. Same input always yields same output.

    The score denominator includes only criteria the visitor actually selected.
    Budget is a hard eligibility constraint, and contributes 20 points when provided.
    """
    budget = answers.get("budget")
    budget = int(budget) if budget not in ("", None) else None
    if budget is not None and budget < 0:
        return []
    denominator = sum(
        weight for key, weight in WEIGHTS.items() if answers.get(key) not in ("", None)
    )
    matches: list[Recommendation] = []
    for product in products:
        variants = [
            variant
            for variant in getattr(product, "variants", ())
            if variant.stock > 0
            and getattr(variant, "is_active", True)
            and (budget is None or variant.price_tyiyn <= budget)
        ]
        if not variants or not getattr(product, "is_active", True):
            continue
        variant = min(variants, key=lambda v: (v.price_tyiyn, getattr(v, "id", 0)))
        score = 0
        reasons: list[str] = []
        for key, weight in WEIGHTS.items():
            expected = answers.get(key)
            if expected in ("", None):
                continue
            if key == "budget":
                matched = True
            else:
                actual = getattr(product, key, None)
                if key == "category" and actual is None:
                    actual = getattr(product, "gender", None)
                matched = _matches(actual, expected)
            if matched:
                score += weight
                reasons.append(f"Подходит: {LABELS[key]}")
        percent = round(score / denominator * 100) if denominator else 0
        matches.append(Recommendation(product, variant, percent, tuple(reasons)))
    matches.sort(key=lambda rec: (-rec.match_percent, rec.variant.price_tyiyn, rec.product.slug))
    return matches[:limit]
